"""Translation gateway with circuit breaker and provider fallback chain."""

import logging
import time
from dataclasses import dataclass

from services.worker.router.clients.deepl import DeepLClient
from services.worker.router.clients.openrouter import OpenRouterClient
from services.worker.router.prompts import build_translation_prompt

logger = logging.getLogger(__name__)

# Ordered fallback chain, tried after the model the classifier asked for.
#
# Spread across vendors on purpose: the previous chain was two OpenAI models
# plus google/gemini-1.5-flash-latest, which OpenRouter no longer serves and
# now returns "not a valid model ID", so one provider outage exhausted it.
# Each entry is a different vendor and cheaper than the one before.
FALLBACK_OPENROUTER_MODELS = [
    "openai/gpt-4o",
    "google/gemini-3.6-flash",
    "deepseek/deepseek-v4-flash-0731",
]

# DeepL bills per source character, not per token, so its cost has to be
# derived from the request rather than read off the response. At the Pro rate
# of USD 25 per million characters: 2500 cents / 1e6 chars = 2.5 milli-cents
# per character. Adjust if the plan changes.
DEEPL_MILLI_CENTS_PER_CHAR = 2.5


@dataclass
class TranslationResult:
    text: str
    model: str
    cost: int  # milli-cents


class CircuitBreaker:
    """Simple in-memory circuit breaker for a single provider."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout: float = 60.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failures = 0
        self.last_failure_time: float | None = None
        self.state = "closed"  # closed, open, half-open

    def record_success(self) -> None:
        self.failures = 0
        self.state = "closed"

    def record_failure(self) -> None:
        self.failures += 1
        self.last_failure_time = time.monotonic()
        if self.failures >= self.failure_threshold:
            self.state = "open"

    def can_execute(self) -> bool:
        if self.state == "closed":
            return True
        if self.state == "open":
            if self.last_failure_time is None:
                return False
            elapsed = time.monotonic() - self.last_failure_time
            if elapsed >= self.recovery_timeout:
                self.state = "half-open"
                return True
            return False
        # half-open: allow one probe request
        self.state = "open"
        return True


class TranslationGateway:
    """Facade that routes translation requests with retries and fallback."""

    def __init__(
        self,
        deepl: DeepLClient | None = None,
        openrouter: OpenRouterClient | None = None,
    ):
        self.deepl = deepl or DeepLClient()
        self.openrouter = openrouter or OpenRouterClient()
        self.deepl_breaker = CircuitBreaker()
        self.openrouter_breaker = CircuitBreaker()

    def translate(
        self,
        source_text: str,
        source_lang: str,
        target_lang: str,
        provider: str,
        model: str,
        glossary_terms: list[dict] | None = None,
        tm_examples: list[dict] | None = None,
    ) -> TranslationResult:
        """Translate with fallback chain."""
        if provider == "deepl" and self.deepl_breaker.can_execute():
            try:
                result = self.deepl.translate(
                    source_text, source_lang, target_lang
                )
                self.deepl_breaker.record_success()
                return TranslationResult(
                    text=result.text,
                    model="deepl",
                    cost=round(len(source_text) * DEEPL_MILLI_CENTS_PER_CHAR),
                )
            except Exception as exc:
                logger.warning("DeepL translation failed: %s", exc)
                self.deepl_breaker.record_failure()

        # Fallback to OpenRouter, starting with the requested model.
        models = [model] + [m for m in FALLBACK_OPENROUTER_MODELS if m != model]
        last_error: Exception | None = None

        if not self.openrouter_breaker.can_execute():
            raise RuntimeError("OpenRouter circuit breaker is open")

        system_prompt, user_prompt = build_translation_prompt(
            source_text,
            source_lang,
            target_lang,
            context={"genre": "general", "tone": "neutral"},
            glossary_terms=glossary_terms,
            tm_examples=tm_examples,
        )

        for attempt_model in models:
            try:
                response = self.openrouter.translate(
                    model=attempt_model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                )
                self.openrouter_breaker.record_success()
                return TranslationResult(
                    text=response.text,
                    model=response.model,
                    # round, not int: a cheap call costing a fraction of a
                    # milli-cent would otherwise truncate to zero every time.
                    cost=round(response.cost_usd * 100_000),
                )
            except Exception as exc:
                logger.warning("OpenRouter model %s failed: %s", attempt_model, exc)
                last_error = exc

        self.openrouter_breaker.record_failure()
        raise last_error or RuntimeError("All translation providers failed")
