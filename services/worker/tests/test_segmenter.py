"""Tests for the segmenter."""

import pytest

from services.worker.parsers.segmenter import Segmenter


@pytest.fixture
def segmenter():
    return Segmenter()


def test_split_simple_sentence(segmenter):
    text = "This is sentence one. This is sentence two."
    result = segmenter.split(text)
    assert len(result) == 2
    assert result[0] == "This is sentence one."
    assert result[1] == "This is sentence two."


def test_split_greek_sentence(segmenter):
    text = "Αυτή είναι η πρώτη πρόταση. Αυτή είναι η δεύτερη."
    result = segmenter.split(text)
    assert len(result) == 2


def test_split_paragraph_with_max_length(segmenter):
    text = "One. " * 200
    result = segmenter.split_paragraph(text, max_length=100)
    assert len(result) > 1
    assert all(len(r) <= 1000 for r in result)


def test_splits_chinese_on_the_ideographic_full_stop():
    """Chinese puts no space after 。 so a rule requiring trailing whitespace
    never fires and a whole paragraph stays one segment."""
    text = "耶稣继续沿湖行走。他看见西庇太的儿子雅各。他们正在船上收拾鱼网。"
    assert Segmenter().split(text) == [
        "耶稣继续沿湖行走。",
        "他看见西庇太的儿子雅各。",
        "他们正在船上收拾鱼网。",
    ]


def test_splits_chinese_on_full_width_question_and_exclamation():
    text = "你是谁？我不知道！好吧。"
    assert Segmenter().split(text) == ["你是谁？", "我不知道！", "好吧。"]


def test_latin_splitting_is_unchanged_by_the_cjk_rule():
    text = "First sentence. Second sentence! Third?"
    assert Segmenter().split(text) == [
        "First sentence.",
        "Second sentence!",
        "Third?",
    ]
