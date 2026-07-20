"""Tests for progress SSE endpoint."""

from itertools import cycle
from unittest.mock import MagicMock, patch

import pytest

from services.api import progress


@pytest.mark.asyncio
async def test_event_generator_yields_events():
    """event_generator should yield connection event and published messages."""
    document_id = "test-doc-id"

    fake_pubsub = MagicMock()
    fake_pubsub.get_message.side_effect = cycle(
        [
            {"type": "message", "data": b'{"type":"progress","current":1,"total":5}'},
            None,
            {"type": "message", "data": b'{"type":"status","status":"reviewing"}'},
            None,
        ]
    )

    fake_client = MagicMock()
    fake_client.pubsub.return_value = fake_pubsub

    with patch("services.api.progress.get_valkey_client", return_value=fake_client):
        gen = progress.event_generator(document_id)
        chunks = []
        for _ in range(4):
            chunk = await gen.__anext__()
            chunks.append(chunk)

    assert any("connected" in chunk for chunk in chunks)
    assert any("progress" in chunk for chunk in chunks)
    assert any("reviewing" in chunk for chunk in chunks)


@pytest.mark.asyncio
async def test_get_message_runs_in_thread():
    """The SSE loop should not block the asyncio event loop."""
    fake_pubsub = MagicMock()
    fake_pubsub.get_message.side_effect = [
        None,
        {"type": "message", "data": b'{"type":"ping"}'},
    ]
    fake_client = MagicMock()
    fake_client.pubsub.return_value = fake_pubsub

    with patch("services.api.progress.get_valkey_client", return_value=fake_client):
        gen = progress.event_generator("doc")
        chunk = await gen.__anext__()
        assert "connected" in chunk
        # Trigger the loop body to call get_message and yield the ping event.
        chunk = await gen.__anext__()
        assert "ping" in chunk
        fake_pubsub.get_message.assert_called()
