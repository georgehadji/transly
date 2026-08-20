"""Tests for _translate_segment's status guard.

translate_document's outer query selects segments with status in ("pending",
"failed") specifically so a segment that exhausted every provider on a prior
run gets one more attempt. Only the session boundary (SyncSessionLocal) is
stubbed here; _translate_segment and its guard clause run for real.
"""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock

from services.worker.tasks import translate_document as td


def _segment(**overrides) -> SimpleNamespace:
    defaults = dict(
        id="seg-1",
        status="pending",
        source_text="Hello world.",
        target_text=None,
        model_used=None,
        cost=None,
        qa_cost=None,
        qa_flags=None,
        metadata_=None,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _run_translate_segment(segment, monkeypatch):
    fake_session = MagicMock()
    fake_session.query.return_value.filter.return_value.first.return_value = segment

    @contextmanager
    def fake_session_local():
        yield fake_session

    monkeypatch.setattr(td, "SyncSessionLocal", fake_session_local)

    gateway = MagicMock()
    gateway.translate.return_value = MagicMock(
        text="translated", model="test-model", cost=1
    )
    classifier = MagicMock()
    qa_pipeline = MagicMock()
    qa_pipeline.run.return_value = ([], 0)

    td._translate_segment(
        segment_id=segment.id,
        project_id="proj-1",
        source_language="el",
        target_language="en",
        glossary_terms=[],
        classifier=classifier,
        gateway=gateway,
        qa_pipeline=qa_pipeline,
        memo=None,
    )
    return gateway, fake_session


def test_failed_segment_is_retried_not_silently_skipped(monkeypatch):
    """Proof-of-defect reproducer for D1: a segment fetched by the caller's
    own (pending, failed) query must actually be processed, not dropped."""
    segment = _segment(status="failed", metadata_={"failure_reason": "boom"})

    gateway, fake_session = _run_translate_segment(segment, monkeypatch)

    assert gateway.translate.called, "a 'failed' segment must be retried"
    assert segment.status in ("pending", "translated", "qa_flagged")
    assert segment.target_text == "translated"
    assert fake_session.commit.called


def test_pending_segment_still_processes_normally(monkeypatch):
    """No-regression: the existing 'pending' path is unchanged."""
    segment = _segment(status="pending")

    gateway, fake_session = _run_translate_segment(segment, monkeypatch)

    assert gateway.translate.called
    assert segment.target_text == "translated"
    assert fake_session.commit.called


def test_already_completed_segment_is_still_skipped(monkeypatch):
    """Boundary: a segment outside (pending, failed) - e.g. one already
    translated or judged - must remain untouched. The guard was widened to
    include "failed", not opened up to every status."""
    segment = _segment(status="translated", target_text="existing translation")

    gateway, fake_session = _run_translate_segment(segment, monkeypatch)

    assert not gateway.translate.called
    assert segment.target_text == "existing translation"
    assert not fake_session.commit.called


def test_missing_segment_is_a_no_op(monkeypatch):
    """Boundary: segment_id with no matching row must not raise."""
    fake_session = MagicMock()
    fake_session.query.return_value.filter.return_value.first.return_value = None

    @contextmanager
    def fake_session_local():
        yield fake_session

    monkeypatch.setattr(td, "SyncSessionLocal", fake_session_local)

    td._translate_segment(
        segment_id="missing",
        project_id="proj-1",
        source_language="el",
        target_language="en",
        glossary_terms=[],
        classifier=MagicMock(),
        gateway=MagicMock(),
        qa_pipeline=MagicMock(),
        memo=None,
    )
    assert not fake_session.commit.called
