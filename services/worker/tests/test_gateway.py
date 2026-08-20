"""Tests for the translation gateway's provider routing and cost accounting."""

from dataclasses import dataclass

from services.worker.router.gateway import (
    DEEPL_MILLI_CENTS_PER_CHAR,
    CircuitBreaker,
    ModelHealth,
    TranslationGateway,
    order_models_by_health,
)


@dataclass
class _DeepLReply:
    text: str
    detected_source_language: str | None = "EL"


class _StubDeepL:
    def translate(self, text, source_lang, target_lang):
        return _DeepLReply(text="translated")


class _FailingDeepL:
    def translate(self, text, source_lang, target_lang):
        raise RuntimeError("deepl down")


@dataclass
class _OpenRouterReply:
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


class _StubOpenRouter:
    def __init__(self, cost_usd: float = 0.001):
        self._cost = cost_usd

    def translate(self, model, system_prompt, user_prompt):
        return _OpenRouterReply(
            text="translated",
            model=model,
            prompt_tokens=10,
            completion_tokens=10,
            cost_usd=self._cost,
        )


def test_deepl_cost_is_charged_per_source_character():
    gateway = TranslationGateway(deepl=_StubDeepL(), openrouter=_StubOpenRouter())
    source = "Η μετάφραση είναι μια τέχνη."

    result = gateway.translate(source, "el", "en", provider="deepl", model="deepl")

    assert result.model == "deepl"
    assert result.cost == round(len(source) * DEEPL_MILLI_CENTS_PER_CHAR)
    assert result.cost > 0


def test_deepl_cost_scales_with_length():
    gateway = TranslationGateway(deepl=_StubDeepL(), openrouter=_StubOpenRouter())

    short = gateway.translate("abc", "el", "en", provider="deepl", model="deepl")
    long = gateway.translate("abc" * 100, "el", "en", provider="deepl", model="deepl")

    assert long.cost > short.cost


def test_openrouter_cost_does_not_truncate_to_zero():
    # A sub-milli-cent call used to become 0 via int(); it should round instead.
    gateway = TranslationGateway(
        deepl=_StubDeepL(), openrouter=_StubOpenRouter(cost_usd=0.000006)
    )
    result = gateway.translate(
        "text", "el", "en", provider="openrouter", model="openai/gpt-4o-mini"
    )
    assert result.cost == 1


def test_deepl_failure_falls_back_to_openrouter():
    gateway = TranslationGateway(deepl=_FailingDeepL(), openrouter=_StubOpenRouter())
    result = gateway.translate(
        "text", "el", "en", provider="deepl", model="openai/gpt-4o"
    )
    assert result.model == "openai/gpt-4o"


def test_dead_deepl_routes_to_the_pairs_tier_not_the_fallback_head():
    """Regression: with DeepL dead, routing must still decide the model.

    Observed on a live en->zh run: 27 of 32 segments came back on
    openai/gpt-5.6-terra - the head of TRANSLATION_FALLBACK_MODELS - because
    the classifier handed the gateway the literal string "deepl" as the model
    to try first. That is not an OpenRouter model id, so it 400'd, and the
    chain moved to its own first entry instead of the pair's routed tier.

    Wired end to end through the real classifier: the assertion is about what
    a DeepL-routed segment actually runs on, not about either piece alone.
    """
    from services.shared.models import TRANSLATION_FALLBACK_MODELS, tier_for
    from services.worker.router.classifier import SegmentClassifier

    attempted: list[str] = []

    class _RecordingOpenRouter(_StubOpenRouter):
        def translate(self, model, system_prompt, user_prompt):
            attempted.append(model)
            return super().translate(model, system_prompt, user_prompt)

    strategy = SegmentClassifier().classify("A short simple sentence.", "en", "zh")
    assert strategy.provider == "deepl", "this test is about the DeepL path"

    gateway = TranslationGateway(
        deepl=_FailingDeepL(), openrouter=_RecordingOpenRouter()
    )
    result = gateway.translate(
        "A short simple sentence.",
        "en",
        "zh",
        provider=strategy.provider,
        model=strategy.model,
    )

    assert result.model == tier_for("en", "zh").cheap
    assert attempted[0] == tier_for("en", "zh").cheap
    assert "deepl" not in attempted, "the literal 'deepl' is not an OpenRouter model"
    # The bug's signature: the fallback head answering for a routed pair.
    assert attempted[0] != TRANSLATION_FALLBACK_MODELS[0]


def test_gateway_never_sends_the_literal_deepl_to_openrouter():
    """Belt to the classifier's braces.

    Any caller that still passes model="deepl" - older queued tasks, a future
    caller - must not turn it into an OpenRouter request that is guaranteed to
    400. The chain drops it and starts at the configured fallbacks.
    """
    attempted: list[str] = []

    class _RecordingOpenRouter(_StubOpenRouter):
        def translate(self, model, system_prompt, user_prompt):
            attempted.append(model)
            return super().translate(model, system_prompt, user_prompt)

    gateway = TranslationGateway(
        deepl=_FailingDeepL(), openrouter=_RecordingOpenRouter()
    )
    result = gateway.translate("text", "el", "en", provider="deepl", model="deepl")

    assert "deepl" not in attempted
    assert result.model == attempted[0]


def test_order_models_by_health_keeps_configured_order_without_evidence():
    """A4: with no health data every model is treated as healthy and the
    configured order (requested model first) must win."""
    models = ["model-a", "model-b", "model-c"]
    assert order_models_by_health(models, {}) == models


def test_order_models_by_health_sinks_a_failing_model():
    """A4 regression: google/gemini-1.5-flash-latest sat in the fallback chain
    returning HTTP 400 and was retried first on every segment; a model failing
    every call must sink to last."""
    health = {
        "model-a": ModelHealth(),
        "model-b": ModelHealth(),
    }
    health["model-a"].record(True)
    health["model-b"].record(False)
    health["model-b"].record(False)

    # model-b has failed every call (0.0); model-a has one success (1.0), so
    # model-a leads even though it was configured second.
    ordered = order_models_by_health(["model-b", "model-a"], health)
    assert ordered == ["model-a", "model-b"]

    # A mixed record (0.5) ranks between the healthy and the dead model.
    health["model-c"] = ModelHealth()
    health["model-c"].record(True)
    health["model-c"].record(False)
    ordered = order_models_by_health(["model-c", "model-b", "model-a"], health)
    assert ordered == ["model-a", "model-c", "model-b"]


def test_model_health_rolling_window_forgets_old_failures():
    health = ModelHealth()
    for _ in range(19):
        health.record(False)
    health.record(True)
    assert health.success_rate == 0.05

    # Fill the window with successes; the old failures roll out.
    for _ in range(25):
        health.record(True)
    assert health.success_rate == 1.0


def test_circuit_breaker_survives_concurrent_failures():
    """Regression: record_failure/can_execute mutate shared state unlocked
    when 12 pool threads share one TranslationGateway per document. Without
    the lock, concurrent increments of `failures` race and can undercount,
    so the breaker never opens."""
    import threading

    from services.worker.router.gateway import CircuitBreaker

    breaker = CircuitBreaker(failure_threshold=1000)
    threads = [threading.Thread(target=breaker.record_failure) for _ in range(200)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert breaker.failures == 200


def test_half_open_grants_exactly_one_probe_before_resolution():
    """Regression: can_execute() used to fall through the half-open branch by
    flipping straight back to "open" and returning True, and the very next
    call's "open" branch re-granted on the same stale last_failure_time - so
    every caller after the timeout got a probe forever, not just one. Proven
    deterministically (no threading needed): with zero outcomes recorded
    between calls, only the first of many consecutive calls may return True."""
    import time

    breaker = CircuitBreaker(failure_threshold=3, recovery_timeout=0.02)
    for _ in range(3):
        breaker.record_failure()
    assert breaker.state == "open"

    time.sleep(0.05)

    results = [breaker.can_execute() for _ in range(10)]
    assert results == [True] + [False] * 9
    assert breaker.state == "half-open"


def test_half_open_probe_success_reopens_the_breaker_for_everyone():
    """No-regression: once the one probe succeeds, the breaker must return to
    normal - not stay stuck denying every caller for the rest of the run."""
    import time

    breaker = CircuitBreaker(failure_threshold=3, recovery_timeout=0.02)
    for _ in range(3):
        breaker.record_failure()
    time.sleep(0.05)

    assert breaker.can_execute() is True  # the one probe
    breaker.record_success()

    assert breaker.state == "closed"
    assert all(breaker.can_execute() for _ in range(5))


def test_half_open_probe_failure_reopens_and_restarts_the_timeout():
    """Boundary: if the one probe fails, the breaker must go back to fully
    open with a fresh clock, not leave stale state that lets the next caller
    in immediately."""
    import time

    breaker = CircuitBreaker(failure_threshold=3, recovery_timeout=0.02)
    for _ in range(3):
        breaker.record_failure()
    time.sleep(0.05)

    assert breaker.can_execute() is True  # the one probe
    breaker.record_failure()

    assert breaker.state == "open"
    assert breaker.can_execute() is False  # timeout has not elapsed again yet


def test_half_open_denies_concurrent_probes_under_real_thread_contention():
    """Statistical/concurrency confirmation of the same property, using real
    threads racing on can_execute() instead of sequential calls."""
    import threading
    import time

    breaker = CircuitBreaker(failure_threshold=3, recovery_timeout=0.02)
    for _ in range(3):
        breaker.record_failure()
    time.sleep(0.05)

    granted: list[bool] = []
    lock = threading.Lock()

    def worker():
        result = breaker.can_execute()
        with lock:
            granted.append(result)

    threads = [threading.Thread(target=worker) for _ in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sum(granted) == 1, (
        f"expected exactly one probe granted across 50 concurrent callers, "
        f"got {sum(granted)}"
    )


def test_dead_deepl_stops_being_tried_after_the_breaker_opens():
    """With the free quota spent, DeepL returns 456 forever. The breaker must
    stop asking: otherwise every segment of a 2000-segment book pays a failed
    round trip before falling through to OpenRouter."""
    import httpx

    from services.worker.router.clients.deepl import DeepLClient
    from services.worker.router.gateway import TranslationGateway

    deepl_calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        deepl_calls["n"] += 1
        return httpx.Response(456, json={"message": "Quota Exceeded"})

    deepl = DeepLClient(api_key="fake:fx")
    deepl.client = httpx.Client(transport=httpx.MockTransport(handler))

    class _OpenRouter:
        def translate(self, model, system_prompt, user_prompt, **kwargs):
            class _R:
                text = "translated"
                model = "qwen/qwen3.7-plus"
                cost_usd = 0.0001

            return _R()

    gateway = TranslationGateway(deepl=deepl, openrouter=_OpenRouter())

    for _ in range(100):
        result = gateway.translate(
            source_text="o propozitie",
            source_lang="ro",
            target_lang="el",
            provider="deepl",
            model="qwen/qwen3.7-plus",
        )
        assert result.text == "translated"

    # 3 = CircuitBreaker.failure_threshold. Without fail-fast each of these
    # would also have burned 1+2+4s of backoff.
    assert deepl_calls["n"] == 3, (
        f"DeepL was called {deepl_calls['n']} times; the breaker should have "
        "opened after 3"
    )
