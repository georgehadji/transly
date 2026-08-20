"""Embedding client for translation memory."""

import httpx

from services.api.config import settings
from services.shared.models import EMBEDDING_MODEL, OPENROUTER_EMBEDDINGS_URL

# Kept as an alias so existing callers keep working; the value is defined in
# services.shared.models.
DEFAULT_EMBEDDING_MODEL = EMBEDDING_MODEL


class EmbeddingClient:
    def __init__(
        self, api_key: str | None = None, model: str = DEFAULT_EMBEDDING_MODEL
    ):
        self.api_key = api_key or settings.openrouter_api_key
        if not self.api_key:
            raise ValueError("OPENROUTER_API_KEY is not set")
        self.model = model
        self.client = httpx.Client(timeout=60.0)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        response = self.client.post(
            OPENROUTER_EMBEDDINGS_URL,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "input": texts,
            },
        )
        response.raise_for_status()
        data = response.json()
        embeddings = sorted(data["data"], key=lambda x: x["index"])
        return [item["embedding"] for item in embeddings]

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]
