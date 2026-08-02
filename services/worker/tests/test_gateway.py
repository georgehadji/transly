"""Tests for the translation gateway's provider routing and cost accounting."""

from dataclasses import dataclass

from services.worker.router.gateway import (
    DEEPL_MILLI_CENTS_PER_CHAR,
    TranslationGateway,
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
