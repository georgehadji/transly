"""Tests for the segment routing classifier."""

import pytest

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
    assert strategy.model == "deepl"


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
    strategy = classifier.classify(
        "Ceci est une phrase.",
        source_lang="fr",
        target_lang="en",
    )
    assert strategy.provider == "openrouter"


def test_script_matches_language_empty_text(classifier):
    assert classifier._script_matches_language("", "el") is False
    assert classifier._script_matches_language("   ", "ar") is False
