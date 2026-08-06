"""Tests for the translation gateway's provider routing and cost accounting."""

from dataclasses import dataclass

from services.worker.router.gateway import (
    DEEPL_MILLI_CENTS_PER_CHAR,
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
    result = gateway.translate("text", "el", "en", provider="deepl", model="openai/gpt-4o")
    assert result.model == "openai/gpt-4o"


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
