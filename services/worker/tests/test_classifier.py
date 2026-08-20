"""Tests for the segment routing classifier."""

import pytest

from services.shared.models import DEFAULT_TIER, MODEL_ROUTES, tier_for
from services.worker.router.classifier import (
    _DEFAULT_CHEAP_MODEL,
    _DEFAULT_STRONG_MODEL,
    SegmentClassifier,
)


@pytest.fixture
def classifier():
    return SegmentClassifier()


def test_classify_simple_greek_uses_deepl(classifier):
    strategy = classifier.classify(
        "Αυτή είναι μια απλή πρόταση.",
        source_lang="el",
        target_lang="en",
    )
    assert strategy.provider == "deepl"
    # The model field is DeepL's understudy, not a DeepL model id. See
    # test_deepl_strategy_carries_the_routed_model_not_the_string_deepl.
    assert strategy.model == tier_for("el", "en").cheap


def test_deepl_strategy_carries_the_routed_model_not_the_string_deepl(classifier):
    """Regression: a DeepL-routed segment must name a real fallback model.

    `TranslationGateway.translate` builds its OpenRouter chain as
    `[model] + fallbacks`. When this field was the literal "deepl", a dead
    DeepL made every simple segment fire one guaranteed-400 request and then
    land on the *head of the fallback list* - so MODEL_ROUTES was silently
    bypassed for exactly the segments DeepL used to own. Observed on a live
    en->zh book: 27 of 32 segments ran on the fallback head instead of the
    routed qwen tier.

    DeepL is only chosen for text `_is_complex` rejects, so the cheap tier is
    the right understudy: same call the classifier would have made anyway.
    """
    for source, target in (("el", "en"), ("en", "el"), ("en", "zh"), ("el", "zh")):
        strategy = classifier.classify("A short simple sentence.", source, target)
        if strategy.provider != "deepl":
            continue
        assert strategy.model != "deepl"
        assert strategy.model == tier_for(source, target).cheap


def test_classify_simple_english_uses_deepl(classifier):
    strategy = classifier.classify(
        "This is a simple sentence.",
        source_lang="en",
        target_lang="el",
    )
    assert strategy.provider == "deepl"


def test_classify_simple_swedish_uses_deepl(classifier):
    strategy = classifier.classify(
        "Detta är en enkel mening.",
        source_lang="sv",
        target_lang="en",
    )
    assert strategy.provider == "deepl"


def test_classify_simple_arabic_uses_deepl(classifier):
    strategy = classifier.classify(
        "هذه جملة بسيطة.",
        source_lang="ar",
        target_lang="en",
    )
    assert strategy.provider == "deepl"


def test_classify_long_text_uses_openrouter(classifier):
    strategy = classifier.classify(
        " ".join(["word"] * 300),
        source_lang="en",
        target_lang="sv",
    )
    assert strategy.provider == "openrouter"


def test_classify_complex_text_uses_strong_model(classifier):
    strategy = classifier.classify(
        "Line one\nLine two\nLine three\nLine four\nLine five",
        source_lang="el",
        target_lang="en",
    )
    assert strategy.provider == "openrouter"
    # Assert the routing decision, not a model name, so swapping models does
    # not break the test that guards the decision.
    assert strategy.model == _DEFAULT_STRONG_MODEL
    assert strategy.model != _DEFAULT_CHEAP_MODEL


def test_classify_mismatched_script_falls_back_to_openrouter(classifier):
    strategy = classifier.classify(
        "This English text was tagged as Arabic.",
        source_lang="ar",
        target_lang="en",
    )
    assert strategy.provider == "openrouter"


def test_classify_unsupported_language_uses_openrouter(classifier):
    # German, not French: fr became a supported, DeepL-routed language, so the
    # old example started asserting the opposite of what it was written for.
    strategy = classifier.classify(
        "Dies ist ein einfacher Satz.",
        source_lang="de",
        target_lang="en",
    )
    assert strategy.provider == "openrouter"


def test_script_matches_language_empty_text(classifier):
    assert classifier._script_matches_language("", "el") is False
    assert classifier._script_matches_language("   ", "ar") is False


def test_routed_pair_differs_from_the_default_tier(classifier):
    """A1: a language pair in MODEL_ROUTES must route to its own tier, not the
    global constants. Model ranking is not stable across pairs, so the pair
    table is what expresses that."""
    routed = MODEL_ROUTES[("ar", "el")]
    assert routed != DEFAULT_TIER

    # Latin text tagged ar fails the Arabic script check, so DeepL is skipped
    # and a simple segment lands on the routed cheap model.
    strategy = classifier.classify(
        "A simple English sentence.",
        source_lang="ar",
        target_lang="el",
    )
    assert strategy.provider == "openrouter"
    assert strategy.model == routed.cheap

    strategy = classifier.classify(
        "Line one\nLine two\nLine three\nLine four\nLine five",
        source_lang="ar",
        target_lang="el",
    )
    assert strategy.model == routed.strong
    # Only the strong tier is asserted to differ. A route is not required to
    # override both tiers: ar->el measured qwen3.7-plus as its best cheap
    # model, which is also the global default, and forcing a difference there
    # would mean picking a worse model to satisfy a test.
    assert strategy.model != DEFAULT_TIER.strong


def test_close_tm_match_forces_the_cheap_tier(classifier):
    """A3: a segment with a close approved TM match is nearly solved; the
    few-shot example carries the difficulty, so complexity must not escalate
    it to the strong tier."""
    complex_text = "Line one\nLine two\nLine three\nLine four\nLine five"

    close = classifier.classify(
        complex_text, source_lang="el", target_lang="en", tm_distance=0.05
    )
    assert close.model == _DEFAULT_CHEAP_MODEL

    far = classifier.classify(
        complex_text, source_lang="el", target_lang="en", tm_distance=0.20
    )
    assert far.model == _DEFAULT_STRONG_MODEL

    unknown = classifier.classify(
        complex_text, source_lang="el", target_lang="en", tm_distance=None
    )
    assert unknown.model == _DEFAULT_STRONG_MODEL


def test_korean_text_uses_deepl_when_deepl_supports_the_pair(classifier):
    """F1: Korean is now a supported language and DeepL supports KO, so a
    simple Hangul segment routes to DeepL."""
    strategy = classifier.classify(
        "안녕하세요, 오늘은 날씨가 좋습니다.",
        source_lang="ko",
        target_lang="en",
    )
    assert strategy.provider == "deepl"


def test_korean_script_matches_hangul_only(classifier):
    """F1 hardening: the old fallback accepted any Latin text for an unknown
    code, so 'hello' tagged ko would route to DeepL as Korean."""
    assert classifier._script_matches_language("안녕하세요", "ko") is True
    assert classifier._script_matches_language("한국어 문장입니다.", "ko") is True
    # Latin text tagged as Korean must NOT match Hangul.
    assert classifier._script_matches_language("This is English.", "ko") is False
    # A lone Latin letter inside Korean text still matches (mixed content).
    assert classifier._script_matches_language("한국어 O", "ko") is True


def test_classify_simple_chinese_uses_deepl(classifier):
    """DeepL lists ZH as a source language, so a simple Chinese segment must
    not burn an LLM call."""
    strategy = classifier.classify(
        "这是一个简单的句子。",
        source_lang="zh",
        target_lang="el",
    )
    assert strategy.provider == "deepl"


def test_classify_simple_romanian_uses_deepl(classifier):
    strategy = classifier.classify(
        "Aceasta este o propoziție simplă.",
        source_lang="ro",
        target_lang="el",
    )
    assert strategy.provider == "deepl"


def test_greek_text_tagged_chinese_skips_deepl(classifier):
    """The script check is what stops a mislabelled segment reaching DeepL as
    Chinese; Greek carries no Han characters."""
    strategy = classifier.classify(
        "Αυτή είναι μια απλή πρόταση.",
        source_lang="zh",
        target_lang="el",
    )
    assert strategy.provider == "openrouter"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Chinese", "zh"),
        ("zh-CN", "zh"),
        ("zh-Hans", "zh"),
        ("Romanian", "ro"),
        ("ron", "ro"),
    ],
)
def test_normalize_language_code_handles_new_languages(raw, expected):
    assert SegmentClassifier.normalize_language_code(raw) == expected


def test_traditional_chinese_is_not_folded_into_simplified():
    """zh means Simplified. Mapping zh-Hant onto it would emit Simplified for a
    project that asked for Traditional, which is worse than an unknown code."""
    assert SegmentClassifier.normalize_language_code("zh-Hant") != "zh"


@pytest.mark.parametrize("target", ["ko", "zh", "sv"])
def test_english_source_routes_to_deepl_for_supported_targets(classifier, target):
    """en->ko, en->zh and en->sv are all DeepL-supported in both directions, so
    a simple English segment must never reach an LLM."""
    strategy = classifier.classify(
        "This is a simple English sentence.",
        source_lang="en",
        target_lang=target,
    )
    assert strategy.provider == "deepl"


@pytest.mark.parametrize("target", ["ko", "zh", "sv"])
def test_complex_english_falls_through_to_the_default_tier(classifier, target):
    """These pairs have no MODEL_ROUTES entry - no English corpus exists to
    measure them - so they must land on DEFAULT_TIER rather than anything
    pair-specific."""
    strategy = classifier.classify(
        "Line one\nLine two\nLine three\nLine four\nLine five",
        source_lang="en",
        target_lang=target,
    )
    assert strategy.provider == "openrouter"
    assert strategy.model == DEFAULT_TIER.strong


def test_arabic_to_greek_overrides_the_default_strong_tier():
    """ar->el is the one measured pair the global default does not serve best,
    so it is the one route that must survive."""
    from services.shared.models import tier_for

    assert tier_for("ar", "el").strong != DEFAULT_TIER.strong
    assert tier_for("ar", "el") == MODEL_ROUTES[("ar", "el")]


def test_classify_simple_french_uses_deepl(classifier):
    strategy = classifier.classify(
        "Ceci est une phrase simple.",
        source_lang="fr",
        target_lang="el",
    )
    assert strategy.provider == "deepl"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("French", "fr"), ("fra", "fr"), ("fr-FR", "fr")],
)
def test_normalize_language_code_handles_french(raw, expected):
    assert SegmentClassifier.normalize_language_code(raw) == expected


@pytest.mark.parametrize("source", ["en", "el"])
def test_spanish_targets_route_to_deepl(classifier, source):
    """en->es and el->es are the pairs Spanish was added for. Both sides are
    DeepL-supported, so a simple segment must not reach an LLM."""
    text = (
        "This is a simple English sentence."
        if source == "en"
        else "Αυτή είναι μια απλή πρόταση."
    )
    strategy = classifier.classify(text, source_lang=source, target_lang="es")
    assert strategy.provider == "deepl"


def test_classify_simple_spanish_source_uses_deepl(classifier):
    strategy = classifier.classify(
        "Esta es una frase sencilla.",
        source_lang="es",
        target_lang="en",
    )
    assert strategy.provider == "deepl"


@pytest.mark.parametrize("source", ["en", "el"])
def test_complex_spanish_falls_through_to_the_default_tier(classifier, source):
    """No Spanish corpus has been measured, so es pairs have no MODEL_ROUTES
    entry and must land on DEFAULT_TIER rather than anything pair-specific."""
    strategy = classifier.classify(
        "Line one\nLine two\nLine three\nLine four\nLine five",
        source_lang=source,
        target_lang="es",
    )
    assert strategy.provider == "openrouter"
    assert strategy.model == DEFAULT_TIER.strong


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Spanish", "es"), ("spa", "es"), ("español", "es"), ("es-ES", "es")],
)
def test_normalize_language_code_handles_spanish(raw, expected):
    assert SegmentClassifier.normalize_language_code(raw) == expected


def test_canadian_french_is_not_folded_into_french():
    """fr-CA is a distinct DeepL target; folding it onto fr would ship
    Metropolitan French to a project that asked for Quebec."""
    assert SegmentClassifier.normalize_language_code("fr-CA") != "fr"


@pytest.mark.parametrize(
    ("source", "target"),
    [("ro", "ko"), ("ro", "zh"), ("ro", "sv"), ("el", "ar"), ("ro", "fr")],
)
def test_newly_requested_pairs_are_routable(classifier, source, target):
    """These pairs needed no plumbing - every language already shipped - so
    the guard is that they resolve to a real strategy rather than blowing up
    or silently falling off the supported set."""
    from services.shared.constants import SUPPORTED_LANGUAGES

    assert source in SUPPORTED_LANGUAGES and target in SUPPORTED_LANGUAGES
    strategy = classifier.classify(
        "Line one\nLine two\nLine three\nLine four\nLine five",
        source_lang=source,
        target_lang=target,
    )
    assert strategy.provider == "openrouter"
    assert strategy.model


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Maori", "mi"), ("Māori", "mi"), ("mri", "mi"), ("te reo maori", "mi")],
)
def test_normalize_language_code_handles_maori(raw, expected):
    assert SegmentClassifier.normalize_language_code(raw) == expected


def test_maori_is_latin_script_so_it_passes_the_script_check(classifier):
    """Maori is Latin with macrons, so it needs no new script rule - but the
    macrons must not trip the letter check."""
    assert classifier._script_matches_language(
        "Ko te reo Māori te reo rangatira.", "mi"
    )
    assert classifier._script_matches_language("He aha te mea nui o te ao?", "mi")


@pytest.mark.parametrize("source", ["el", "en"])
def test_maori_target_pairs_are_routable(classifier, source):
    from services.shared.constants import SUPPORTED_LANGUAGES
    from services.shared.models import tier_for

    assert "mi" in SUPPORTED_LANGUAGES
    strategy = classifier.classify(
        "Line one\nLine two\nLine three\nLine four\nLine five",
        source_lang=source,
        target_lang="mi",
    )
    assert strategy.provider == "openrouter"
    # el->mi is measured and routed; en->mi is not (the run died on OpenRouter
    # 402) and falls through to the default. tier_for expresses both without
    # this test having to encode which is which.
    assert strategy.model == tier_for(source, "mi").strong


def test_maori_overrides_the_cheap_tier_too(classifier):
    """el->mi is the only pair where the cheap default is bad in absolute
    terms (3.84), so even a simple segment must not get it."""
    strategy = classifier.classify(
        "Mia apli protasi sta ellinika.",
        source_lang="el",
        target_lang="mi",
    )
    assert strategy.model != DEFAULT_TIER.cheap


# --- Hy-MT2 coverage languages (ja, de, it, pt, ru, tr, th, vi, hi, pl, cs,
# nl, uk, he, fa, ur) - none are DeepL-supported yet, so every pair routes
# through OpenRouter and falls back to DEFAULT_TIER since none has been
# blind-judged into MODEL_ROUTES.


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("en", "ja"),
        ("en", "de"),
        ("en", "it"),
        ("en", "pt"),
        ("en", "ru"),
        ("en", "tr"),
        ("en", "th"),
        ("en", "vi"),
        ("en", "hi"),
        ("en", "pl"),
        ("en", "cs"),
        ("en", "nl"),
        ("en", "uk"),
        ("en", "he"),
        ("en", "fa"),
        ("en", "ur"),
    ],
)
def test_hy_mt2_coverage_languages_are_routable(classifier, source, target):
    """None of these are DeepL-supported, so even a short simple segment must
    still resolve to a real OpenRouter strategy rather than raising or
    silently dropping the pair."""
    from services.shared.constants import SUPPORTED_LANGUAGES

    assert source in SUPPORTED_LANGUAGES and target in SUPPORTED_LANGUAGES
    strategy = classifier.classify("Hello there.", source_lang=source, target_lang=target)
    assert strategy.provider == "openrouter"
    assert strategy.model == DEFAULT_TIER.cheap


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Japanese", "ja"),
        ("jpn", "ja"),
        ("German", "de"),
        ("Deutsch", "de"),
        ("Italian", "it"),
        ("Portuguese", "pt"),
        ("pt-PT", "pt"),
        ("Russian", "ru"),
        ("Turkish", "tr"),
        ("Thai", "th"),
        ("Vietnamese", "vi"),
        ("Hindi", "hi"),
        ("Polish", "pl"),
        ("Czech", "cs"),
        ("Dutch", "nl"),
        ("Ukrainian", "uk"),
        ("Hebrew", "he"),
        ("Persian", "fa"),
        ("Farsi", "fa"),
        ("Urdu", "ur"),
    ],
)
def test_normalize_language_code_handles_hy_mt2_coverage_languages(raw, expected):
    assert SegmentClassifier.normalize_language_code(raw) == expected


def test_brazilian_portuguese_is_not_folded_into_portuguese():
    """pt-BR is a distinct variant some providers treat as its own target,
    unlike pt-PT which is simply the explicit tag for what "pt" means here."""
    assert SegmentClassifier.normalize_language_code("pt-BR") != "pt"


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("これは簡単な文です。", "ja"),
        ("Дуже проста пропозиція.", "ru"),
        ("Це дуже просте речення.", "uk"),
        ("यह एक सरल वाक्य है।", "hi"),
        ("นี่คือประโยคง่ายๆ", "th"),
        ("זהו משפט פשוט.", "he"),
        ("این یک جمله ساده است.", "fa"),
        ("یہ ایک سادہ جملہ ہے۔", "ur"),
    ],
)
def test_new_script_rules_match_their_own_language(classifier, text, language):
    assert classifier._script_matches_language(text, language)


@pytest.mark.parametrize(
    ("text", "language"),
    [
        # Cyrillic must not pass as Japanese, and kana must not pass as Cyrillic.
        ("Дуже проста пропозиція.", "ja"),
        ("これは簡単な文です。", "ru"),
        # Devanagari and Thai are distinct blocks from everything above.
        ("यह एक सरल वाक्य है।", "th"),
        ("นี่คือประโยคง่ายๆ", "hi"),
    ],
)
def test_new_script_rules_reject_other_languages(classifier, text, language):
    assert not classifier._script_matches_language(text, language)
