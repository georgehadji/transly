"""Translation Memory storage, search, and reranking."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.sql import func

from services.api.models import TranslationMemoryEntry
from services.worker.embeddings import EmbeddingClient


class TranslationMemory:
    def __init__(
        self,
        session: Session,
        embedding_client: EmbeddingClient | None = None,
    ):
        self.session = session
        self.embedding_client = embedding_client or EmbeddingClient()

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
            candidates.append({
                "id": str(entry.id),
                "source_text": entry.source_text,
                "target_text": entry.target_text,
                "distance": float(dist),
                "approved": bool(entry.approved),
            })

        return candidates

    def rerank(
        self,
        query: str,
        candidates: list[dict],
        top_n: int = 3,
    ) -> list[dict]:
        """Rerank candidates using OpenRouter reranker."""
        if not candidates:
            return []

        try:
            import os
            import httpx

            documents = [c["source_text"] for c in candidates]
            response = httpx.post(
                "https://openrouter.ai/api/v1/rerank",
                headers={
                    "Authorization": f"Bearer {os.getenv('OPENROUTER_API_KEY')}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "cohere/rerank-v3.5",
                    "query": query,
                    "documents": documents,
                    "top_n": top_n,
                },
                timeout=60.0,
            )
            response.raise_for_status()
            data = response.json()

            reranked = []
            for item in data.get("results", []):
                idx = item["index"]
                reranked.append({
                    **candidates[idx],
                    "rerank_score": item.get("relevance_score"),
                })
            return reranked
        except Exception:
            # Fallback to vector similarity order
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
