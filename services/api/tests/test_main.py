"""Tests for FastAPI app."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from services.api.main import app


@pytest.fixture
def client():
    return TestClient(app)


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "version" in data


def test_ready_success(client):
    with (
        patch("services.api.main.AsyncSessionLocal") as mock_session_factory,
        patch("services.api.main.get_valkey_client") as mock_valkey_factory,
    ):
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        mock_session_factory.return_value = session

        valkey_client = MagicMock()
        mock_valkey_factory.return_value = valkey_client

        response = client.get("/ready")
        assert response.status_code == 200
        assert response.json()["status"] == "ready"


def test_ready_database_failure(client):
    with (
        patch("services.api.main.AsyncSessionLocal") as mock_session_factory,
    ):
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        session.execute = AsyncMock(side_effect=RuntimeError("DB down"))
        mock_session_factory.return_value = session

        response = client.get("/ready")
        assert response.status_code == 503
        assert "Database unavailable" in response.json()["detail"]
