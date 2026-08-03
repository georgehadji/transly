"""OpenRouter API client with retry and fallback."""

from dataclasses import dataclass

import httpx

from services.api.config import settings
from services.shared.models import (
    FALLBACK_MODEL_PRICING,
    MODEL_PRICING,
    OPENROUTER_CHAT_URL,
)

# Base URL derived from the chat endpoint so the host is stated in one place.
OPENROUTER_BASE_URL = OPENROUTER_CHAT_URL.rsplit("/chat/completions", 1)[0]


@dataclass
class OpenRouterResponse:
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


class OpenRouterClient:
    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or settings.openrouter_api_key
        if not self.api_key:
            raise ValueError("OPENROUTER_API_KEY is not set")
        self.client = httpx.Client(
            base_url=OPENROUTER_BASE_URL,
            timeout=120.0,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )

    def translate(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_retries: int = 3,
    ) -> OpenRouterResponse:
        last_error = None
        for attempt in range(max_retries + 1):
            try:
                response = self.client.post(
                    "/chat/completions",
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.3,
                        "max_tokens": 2048,
                    },
                )
                response.raise_for_status()
                data = response.json()
                choice = data["choices"][0]
                message = choice["message"].get("content")
                # Some models answer 200 with a null or empty content field,
                # e.g. when they stop on a filter or emit only reasoning. Treat
                # that as a failure so the retry and the provider fallback
                # chain can take over, rather than raising AttributeError.
                if not message or not message.strip():
                    raise RuntimeError(
                        f"{model} returned an empty completion "
                        f"(finish_reason={choice.get('finish_reason')!r})"
                    )
                usage = data.get("usage", {})

                # Approximate cost; production should use model pricing
                cost = self._estimate_cost(
                    model,
                    usage.get("prompt_tokens", 0),
                    usage.get("completion_tokens", 0),
                )

                return OpenRouterResponse(
                    text=message.strip(),
                    model=data.get("model", model),
                    prompt_tokens=usage.get("prompt_tokens", 0),
                    completion_tokens=usage.get("completion_tokens", 0),
                    cost_usd=cost,
                )
            except Exception as e:
                last_error = e
                if attempt < max_retries:
                    import time
                    time.sleep(2 ** attempt)
                continue

        raise last_error or RuntimeError("OpenRouter request failed")

    def _estimate_cost(self, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        """Estimate spend in USD. Rates live in services.shared.models."""
        input_price, output_price = MODEL_PRICING.get(model, FALLBACK_MODEL_PRICING)
        return (prompt_tokens * input_price + completion_tokens * output_price) / 1_000_000
