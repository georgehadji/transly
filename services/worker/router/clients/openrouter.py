"""OpenRouter API client with retry and fallback."""

import os
from dataclasses import dataclass

import httpx

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


@dataclass
class OpenRouterResponse:
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


class OpenRouterClient:
    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.getenv("OPENROUTER_API_KEY")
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
                message = choice["message"]["content"]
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
        # Rough per-million-token pricing; keep updated with OpenRouter docs
        pricing = {
            "openai/gpt-4o-mini": (0.15, 0.6),
            "openai/gpt-4o": (5.0, 15.0),
            "anthropic/claude-3.5-sonnet": (3.0, 15.0),
            "google/gemini-1.5-pro-latest": (3.5, 10.5),
            "google/gemini-1.5-flash-latest": (0.35, 1.05),
        }
        input_price, output_price = pricing.get(model, (5.0, 15.0))
        return (prompt_tokens * input_price + completion_tokens * output_price) / 1_000_000
