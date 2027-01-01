"""Tests for FastAPI app."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from services.api.main import app
from services.api.middleware import RateLimitMiddleware
from services.shared.config import settings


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
    with (patch("services.api.main.AsyncSessionLocal") as mock_session_factory,):
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        session.execute = AsyncMock(side_effect=RuntimeError("DB down"))
        mock_session_factory.return_value = session

        response = client.get("/ready")
        assert response.status_code == 503
        # Equality, not containment: the route is public and driver errors
        # carry the host, database and user.
        assert response.json() == {"detail": "Database unavailable"}


def test_ready_valkey_failure(client):
    with (
        patch("services.api.main.AsyncSessionLocal") as mock_session_factory,
        patch("services.api.main.get_valkey_client", side_effect=RuntimeError("valkey:6379")),
    ):
        session = AsyncMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        mock_session_factory.return_value = session

        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json() == {"detail": "Valkey unavailable"}


def test_rate_limited_response_is_readable_by_the_browser(client):
    over_limit = MagicMock()
    over_limit.pipeline.return_value.execute.return_value = (10**9, 30)
    origin = settings.cors_origin_list[0]

    with patch.object(RateLimitMiddleware, "client", over_limit):
        response = client.get("/health", headers={"Origin": origin})

    assert response.status_code == 429
    assert response.headers["Access-Control-Allow-Origin"] == origin
    assert response.headers["X-Content-Type-Options"] == "nosniff"
