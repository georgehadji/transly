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


def _cacheable_system_message(system_prompt: str) -> dict:
    """System message marked as a prompt-cache breakpoint.

    Verified against OpenRouter rather than assumed:

    - Qwen does NOT cache implicitly. A 1701-token system prompt sent twice as
      a plain string reported cached_tokens 0 both times and identical cost.
      With this breakpoint the second call read 1684 cached tokens and cost
      8.1x less. gpt-5.6-terra caches automatically, and the marker is
      harmless there.
    - Below roughly 1k tokens nothing caches: a 229-token prefix reported
      cache_write_tokens 0 as well as cached_tokens 0, so no write premium is
      charged for marking a prompt that turns out to be too short. That is why
      this is applied unconditionally instead of guarded by a length check
      whose threshold is a provider detail we would have to track.
    """
    return {
        "role": "system",
        "content": [
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ],
    }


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
        # Some models (e.g. x-ai/grok-4.6, google/gemini-3.7-flash,
        # qwen/qwen3.8-2.4t-a95b) always reason internally and reject
        # reasoning.enabled=false with a 400, even though most models accept
        # it. Detected from the response body rather than a hardcoded model
        # list, so a model added later that has the same restriction is
        # handled without editing this file again.
        force_reasoning = False
        for attempt in range(max_retries + 1):
            try:
                payload: dict = {
                    "model": model,
                    "messages": [
                        _cacheable_system_message(system_prompt),
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.3,
                    "max_tokens": 2048,
                }
                if not settings.reasoning_enabled and not force_reasoning:
                    payload["reasoning"] = {"enabled": False}
                response = self.client.post("/chat/completions", json=payload)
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

                # Prefer the cost OpenRouter actually billed. The local
                # estimate multiplies prompt_tokens by the full input rate,
                # which over-states a cached call by up to 10x now that the
                # system prompt carries a cache breakpoint - cached tokens are
                # still counted in prompt_tokens but billed at the read rate.
                # The estimate remains the fallback for responses without a
                # usage.cost field, and for the stub clients used in tests.
                reported = usage.get("cost")
                cost = (
                    float(reported)
                    if isinstance(reported, (int, float))
                    else self._estimate_cost(
                        model,
                        usage.get("prompt_tokens", 0),
                        usage.get("completion_tokens", 0),
                    )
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
                if (
                    not force_reasoning
                    and isinstance(e, httpx.HTTPStatusError)
                    and e.response.status_code == 400
                    and "reasoning is mandatory" in e.response.text.lower()
                ):
                    force_reasoning = True
                    continue
                if attempt < max_retries:
                    import time

                    time.sleep(2**attempt)
                continue

        raise last_error or RuntimeError("OpenRouter request failed")

    def _estimate_cost(
        self, model: str, prompt_tokens: int, completion_tokens: int
    ) -> float:
        """Estimate spend in USD. Rates live in services.shared.models."""
        input_price, output_price = MODEL_PRICING.get(model, FALLBACK_MODEL_PRICING)
        return (
            prompt_tokens * input_price + completion_tokens * output_price
        ) / 1_000_000
