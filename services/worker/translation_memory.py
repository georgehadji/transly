"""Translation Memory storage, search, and reranking."""

import logging
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.shared.config import settings
from services.shared.models import OPENROUTER_RERANK_URL, RERANK_MODELS
from services.shared.models_db import TranslationMemoryEntry
from services.worker.embeddings import EmbeddingClient

logger = logging.getLogger(__name__)


class TranslationMemory:
    def __init__(
        self,
        session: Session,
        embedding_client: EmbeddingClient | None = None,
        rerank_models: list[str] | None = None,
    ):
        self.session = session
        self.embedding_client = embedding_client or EmbeddingClient()
        self.rerank_models = rerank_models or RERANK_MODELS

    def add(
        self,
        project_id: UUID,
        source_text: str,
        target_text: str,
        model_used: str,
        approved: bool = False,
    ) -> TranslationMemoryEntry:
        embedding = self.embedding_client.embed_one(source_text)
        entry = TranslationMemoryEntry(
            project_id=project_id,
            source_text=source_text,
            target_text=target_text,
            embedding=embedding,
            model_used=model_used,
            approved=1 if approved else 0,
        )
        self.session.add(entry)
        self.session.commit()
        return entry

    def search(
        self,
        project_id: UUID,
        source_text: str,
        top_k: int = 5,
        distance_threshold: float = 0.35,
        approved_only: bool = True,
    ) -> list[dict]:
        """Search TM by vector similarity. Returns list of candidate matches."""
        try:
            embedding = self.embedding_client.embed_one(source_text)
        except Exception:
            return []

        distance = TranslationMemoryEntry.embedding.cosine_distance(embedding)
        query = (
            select(
                TranslationMemoryEntry,
                distance.label("distance"),
            )
            .where(TranslationMemoryEntry.project_id == project_id)
            .where(distance < distance_threshold)
        )
        if approved_only:
            query = query.where(TranslationMemoryEntry.approved == 1)
        query = query.order_by(distance).limit(top_k)
        result = self.session.execute(query)

        candidates = []
        for entry, dist in result:
            candidates.append(
                {
                    "id": str(entry.id),
                    "source_text": entry.source_text,
                    "target_text": entry.target_text,
                    "distance": float(dist),
                    "approved": bool(entry.approved),
                }
            )

        return candidates

    def rerank(
        self,
        query: str,
        candidates: list[dict],
        top_n: int = 3,
    ) -> list[dict]:
        """Rerank candidates, trying each reranker in turn.

        A single hardcoded model meant one deprecation or outage silently
        dropped the project back to raw vector order, which is the whole point
        of reranking lost without a trace. Each model is tried in order and the
        failures are logged; only when all of them fail does vector order stand.
        """
        if not candidates:
            return []

        documents = [c["source_text"] for c in candidates]
        headers = {
            "Authorization": f"Bearer {settings.openrouter_api_key}",
            "Content-Type": "application/json",
        }

        for model in self.rerank_models:
            try:
                response = httpx.post(
                    OPENROUTER_RERANK_URL,
                    headers=headers,
                    json={
                        "model": model,
                        "query": query,
                        "documents": documents,
                        "top_n": top_n,
                    },
                    timeout=60.0,
                )
                response.raise_for_status()
                results = response.json().get("results", [])
                if not results:
                    raise ValueError("reranker returned no results")

                return [
                    {
                        **candidates[item["index"]],
                        "rerank_score": item.get("relevance_score"),
                        "rerank_model": model,
                    }
                    for item in results
                ]
            except Exception as exc:
                logger.warning("Reranker %s failed: %s", model, exc)

        logger.warning("All rerankers failed; falling back to vector similarity order")
        return candidates[:top_n]

    def get_examples(
        self,
        project_id: UUID,
        source_text: str,
        top_k: int = 3,
    ) -> list[dict]:
        """Get the best few-shot examples for a segment."""
        candidates = self.search(project_id, source_text, top_k=top_k * 2)
        return self.rerank(source_text, candidates, top_n=top_k)
