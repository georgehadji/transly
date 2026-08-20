"""Translation gateway with circuit breaker and provider fallback chain."""

import logging
import threading
import time
from dataclasses import dataclass

from services.shared.models import (
    DEEPL_MILLI_CENTS_PER_CHAR,
    TRANSLATION_FALLBACK_MODELS,
)
from services.worker.router.clients.deepl import DeepLClient
from services.worker.router.clients.openrouter import OpenRouterClient
from services.worker.router.prompts import build_translation_prompt

logger = logging.getLogger(__name__)

# Re-exported from services.shared.models, which is the single place model ids
# and pricing are defined.
FALLBACK_OPENROUTER_MODELS = TRANSLATION_FALLBACK_MODELS


@dataclass
class TranslationResult:
    text: str
    model: str
    cost: int  # milli-cents


class ModelHealth:
    """Rolling success window for one model.

    A static fallback list cannot react to a model that starts failing mid-run
    - google/gemini-1.5-flash-latest sat in the chain returning HTTP 400, and
    deepseek-v4-flash returned null completions on 3 of 7 calls, and both were
    retried first on every segment. A rolling window lets a failing model sink
    to last within one document while a recovering one climbs back.
    """

    WINDOW = 20

    def __init__(self) -> None:
        self._outcomes: list[bool] = []  # True = success

    def record(self, success: bool) -> None:
        self._outcomes.append(success)
        if len(self._outcomes) > self.WINDOW:
            self._outcomes.pop(0)

    @property
    def success_rate(self) -> float:
        if not self._outcomes:
            return 1.0  # optimistic: no evidence yet, keep configured order
        return sum(self._outcomes) / len(self._outcomes)


def order_models_by_health(
    models: list[str],
    health: dict[str, ModelHealth],
) -> list[str]:
    """Order candidates by rolling success rate, configured order as tie-break.

    Unknown models count as healthy (rate 1.0), so the configured order rules
    until real evidence arrives; sorted() is stable, so ties preserve it.
    """
    return sorted(
        models,
        key=lambda m: -(health[m].success_rate if m in health else 1.0),
    )


class CircuitBreaker:
    """Simple in-memory circuit breaker for a single provider.

    Shared across every thread of the pool translating one document
    (TranslationGateway is built once per document run), so all state
    mutation - including the half-open probe flip inside can_execute - goes
    through one lock. Un-locked, concurrent record_failure calls could race
    on `failures` and never cross failure_threshold.
    """

    def __init__(self, failure_threshold: int = 3, recovery_timeout: float = 60.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failures = 0
        self.last_failure_time: float | None = None
        self.state = "closed"  # closed, open, half-open
        self._lock = threading.Lock()

    def record_success(self) -> None:
        with self._lock:
            self.failures = 0
            self.state = "closed"

    def record_failure(self) -> None:
        with self._lock:
            self.failures += 1
            self.last_failure_time = time.monotonic()
            if self.failures >= self.failure_threshold:
                self.state = "open"

    def can_execute(self) -> bool:
        with self._lock:
            if self.state == "closed":
                return True
            if self.state == "half-open":
                # A probe is already in flight; deny concurrent callers until
                # its outcome resolves the state via record_success/
                # record_failure. The old code fell through to "flip back to
                # open and return True" here, and the very next call's "open"
                # branch re-granted on the same stale last_failure_time - so
                # every caller after the timeout got a probe, not just one.
                return False
            if self.last_failure_time is None:
                return False
            elapsed = time.monotonic() - self.last_failure_time
            if elapsed >= self.recovery_timeout:
                self.state = "half-open"
                return True
            return False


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
        # Per-model rolling health (A4), shared across every segment of the
        # document this gateway instance was created for. Guarded by its own
        # lock since concurrent threads both create and mutate ModelHealth
        # entries (check-then-insert is not safe unlocked).
        self._model_health: dict[str, ModelHealth] = {}
        self._health_lock = threading.Lock()

    def _record_health(self, model: str, success: bool) -> None:
        with self._health_lock:
            self._model_health.setdefault(model, ModelHealth()).record(success)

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

        # Fallback to OpenRouter, starting with the requested model, ordered by
        # rolling health: a model failing every call sinks to last within this
        # document instead of being retried first on every segment.
        # "deepl" names a provider, not an OpenRouter model, so it can only
        # 400 here. The classifier no longer emits it; this guards callers
        # that predate that fix - a task queued before deploy, say - from
        # spending a round trip to discover it.
        requested = [model] if model != "deepl" else []
        models = requested + [m for m in FALLBACK_OPENROUTER_MODELS if m != model]
        models = order_models_by_health(models, self._model_health)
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
                self._record_health(attempt_model, True)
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
                self._record_health(attempt_model, False)
                last_error = exc

        self.openrouter_breaker.record_failure()
        raise last_error or RuntimeError("All translation providers failed")
