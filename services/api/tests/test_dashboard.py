"""Tests for the dashboard terminology variance report (C3)."""

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from services.api.main import app
from services.api.routers.dashboard import (
    build_terminology_variance,
    collect_targets_for_terms,
    extract_rendering,
)
from services.shared.db import get_db


def _entry(source_term: str, target_term: str):
    class _Entry:
        pass

    entry = _Entry()
    entry.source_term = source_term
    entry.target_term = target_term
    return entry


def test_extract_rendering_prefers_the_expected_glossary_term():
    # The expected translation appearing in the target is the rendering.
    assert extract_rendering("Οι Ρωμιοί είναι λαός της Γραφής.", "Ρωμιοί") == "Ρωμιοί"


def test_extract_rendering_surfaces_unexpected_renderings():
    # A segment that rendered the term differently surfaces the whole target,
    # so the reviewer sees what was actually produced.
    rendering = extract_rendering("Η Ρώμη είναι η πρωτεύουσα της Ιταλίας.", "Ρωμιοί")
    assert rendering == "Η Ρώμη είναι η πρωτεύουσα της Ιταλίας."


def test_terminology_variance_counts_distinct_renderings():
    """C3 regression: the Arabic book's central term الروم came out as
    Ρωμαίοι ×15, Ρώμη ×13, Ρωμαίων ×8, Ρομ and Ρόμ; the variance must be a
    reviewable list instead of an invisible problem."""
    entry = _entry("الروم", "Ρωμιοί")
    targets = [
        "Οι Ρωμιοί έζησαν στην Ανατολή.",  # expected
        "Οι Ρωμιοί έζησαν στην Ανατολή.",  # expected again
        "Η Ρώμη ήταν πρωτεύουσα.",  # city, wrong
        "Οι Ρωμαίοι κατέκτησαν.",  # Romans, wrong
    ]
    report = build_terminology_variance([entry], {"الروم": targets})

    assert len(report) == 1
    row = report[0]
    assert row["source_term"] == "الروم"
    assert row["total_segments"] == 4
    assert row["renderings"]["Ρωμιοί"] == 2
    assert row["renderings"]["Η Ρώμη ήταν πρωτεύουσα."] == 1
    assert row["renderings"]["Οι Ρωμαίοι κατέκτησαν."] == 1


def test_terminology_variance_skips_empty_targets():
    entry = _entry("الروم", "Ρωμιοί")
    report = build_terminology_variance([entry], {"الروم": ["", "Οι Ρωμιοί."]})
    assert report[0]["total_segments"] == 2
    assert report[0]["renderings"] == {"Ρωμιοί": 1}


def test_terms_match_literally_and_ignore_case():
    segments = [("Gain of 50% today", "a"), ("Gain of 500 today", "b"), ("Ο ΛΟΓΟΣ", "c")]
    assert collect_targets_for_terms({"gain", "50%", "λόγος", "λογος"}, segments) == {
        "gain": ["a", "b"],
        "50%": ["a"],  # not a wildcard
        "λόγος": [],  # accents still count
        "λογος": ["c"],  # final sigma folds
    }


def test_query_count_does_not_grow_with_the_glossary(client):
    def queries_with(glossary_size: int) -> int:
        result = MagicMock()
        result.all.return_value = []
        result.scalar_one.return_value = 0
        result.scalars.return_value.all.return_value = [
            _entry(f"term {i}", "target") for i in range(glossary_size)
        ]
        db = MagicMock(execute=AsyncMock(return_value=result))
        app.dependency_overrides[get_db] = lambda: db
        with patch("services.api.routers.dashboard.get_project", new=AsyncMock()):
            response = client.get(f"/projects/{uuid4()}/dashboard")
        assert response.status_code == 200
        assert len(response.json()["terminology_variance"]) == glossary_size
        return db.execute.await_count

    assert queries_with(1) == queries_with(50)
