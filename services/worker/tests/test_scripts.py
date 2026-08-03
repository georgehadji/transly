"""Tests for shared Unicode script detection.

Routing and QA both depend on this: the classifier uses it to keep mislabelled
segments away from DeepL, and the ConsistencyAgent uses it to spot output that
is still in the source script.
"""

import pytest

from services.shared.scripts import (
    dominant_script_language,
    script_letter_counts,
    script_matches_language,
)


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("这是一个简单的句子。", "zh"),
        ("繁體字也是漢字", "zh"),
        ("Aceasta este o propoziție simplă.", "ro"),
        ("Αυτή είναι μια απλή πρόταση.", "el"),
        ("이것은 간단한 문장입니다.", "ko"),
    ],
)
def test_script_matches_its_own_language(text, language):
    assert script_matches_language(text, language)


@pytest.mark.parametrize(
    ("text", "language"),
    [
        # Greek and Latin carry no Han characters, so neither may pass as zh.
        ("Αυτή είναι μια απλή πρόταση.", "zh"),
        ("Aceasta este o propoziție simplă.", "zh"),
        ("이것은 한국어입니다.", "zh"),
        ("这是中文。", "el"),
        ("", "zh"),
        ("   ", "zh"),
    ],
)
def test_script_rejects_other_languages(text, language):
    assert not script_matches_language(text, language)


def test_cjk_punctuation_alone_is_not_chinese():
    """The full-width period lives in the CJK punctuation block, which is
    excluded on purpose: punctuation is not a script signal."""
    assert not script_matches_language("。、「」", "zh")


def test_romanian_diacritics_count_as_latin():
    counts = script_letter_counts("șțăîâ")
    assert counts["en"] == 5


def test_korean_with_hanja_still_resolves_to_korean():
    """Hanja are Han characters, so a ko segment contributes some zh counts.
    The Hangul majority must still win the dominant vote."""
    text = "대한민국 大韓民國 국민은 모두 평등하다"
    counts = script_letter_counts(text)
    assert counts["zh"] > 0
    assert dominant_script_language(text) == "ko"


def test_chinese_text_is_dominantly_chinese():
    assert dominant_script_language("这是一个简单的句子") == "zh"


def test_romanian_text_is_dominantly_latin():
    assert dominant_script_language("Aceasta este o propoziție") == "en"
