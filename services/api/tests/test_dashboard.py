"""Tests for the dashboard terminology variance report (C3)."""

from services.api.routers.dashboard import (
    build_terminology_variance,
    extract_rendering,
)


def _entry(source_term: str, target_term: str):
    class _Entry:
        pass

    entry = _Entry()
    entry.source_term = source_term
    entry.target_term = target_term
    return entry


def test_extract_rendering_prefers_the_expected_glossary_term():
    # The expected translation appearing in the target is the rendering.
    assert (
        extract_rendering("Οι Ρωμιοί είναι λαός της Γραφής.", "Ρωμιοί")
        == "Ρωμιοί"
    )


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
        "Η Ρώμη ήταν πρωτεύουσα.",          # city, wrong
        "Οι Ρωμαίοι κατέκτησαν.",           # Romans, wrong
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


def test_like_pattern_escapes_wildcards():
    from services.api.routers.dashboard import _like_pattern

    # A literal '%' or '_' in a glossary term must match itself, not act as a
    # LIKE wildcard, or the variance report would count unrelated segments.
    assert _like_pattern("50%") == "%50\\%%"
    assert _like_pattern("a_b") == "%a\\_b%"
    assert _like_pattern("plain") == "%plain%"
    assert _like_pattern("a\\b") == "%a\\\\b%"
