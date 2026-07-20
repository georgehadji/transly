"""Tests for TranslationMemory storage and retrieval."""

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from services.worker.translation_memory import TranslationMemory


class FakeEmbeddingClient:
    def embed_one(self, text: str) -> list[float]:
        return [float(len(text) % 10)] * 1536


@pytest.fixture
def tm_session():
    """Return a mock SQLAlchemy session."""
    session = MagicMock(spec=Session)
    session.add = MagicMock()
    session.commit = MagicMock()
    return session


def test_add_stores_embedding_and_commits(tm_session):
    tm = TranslationMemory(tm_session, embedding_client=FakeEmbeddingClient())
    project_id = uuid4()
    tm.add(
        project_id=project_id,
        source_text="hello",
        target_text="γειά",
        model_used="test",
        approved=True,
    )
    tm_session.add.assert_called_once()
    tm_session.commit.assert_called()


def test_search_defaults_to_approved_only(tm_session):
    tm = TranslationMemory(tm_session, embedding_client=FakeEmbeddingClient())
    project_id = uuid4()

    captured_queries = []

    def fake_execute(query):
        captured_queries.append(query)
        mock = MagicMock()
        mock.all.return_value = []
        return mock

    tm_session.execute = fake_execute
    tm.search(project_id, "hello", top_k=5)

    assert len(captured_queries) == 1
    query_str = str(captured_queries[0])
    assert "approved" in query_str


def test_rerank_falls_back_to_vector_order():
    session = MagicMock(spec=Session)
    candidates = [
        {"source_text": "a", "target_text": "b"},
        {"source_text": "c", "target_text": "d"},
    ]
    tm = TranslationMemory(session, embedding_client=FakeEmbeddingClient())
    results = tm.rerank("query", candidates, top_n=1)
    assert len(results) == 1
    assert results[0]["source_text"] == "a"


def test_get_examples_returns_empty_when_search_fails():
    session = MagicMock(spec=Session)
    session.execute.return_value.all.return_value = []
    tm = TranslationMemory(session, embedding_client=FakeEmbeddingClient())
    examples = tm.get_examples(uuid4(), "query", top_k=2)
    assert examples == []


def test_get_examples_calls_search_with_approved_only():
    session = MagicMock(spec=Session)
    session.execute.return_value.all.return_value = []
    tm = TranslationMemory(session, embedding_client=FakeEmbeddingClient())

    with patch.object(tm, "search", return_value=[]) as mock_search:
        tm.get_examples(uuid4(), "query", top_k=2)

    mock_search.assert_called_once()
    # search defaults to approved_only=True, so the call uses the default.
    assert "approved_only" not in mock_search.call_args.kwargs
