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
