"""Shared test fixtures and overrides for the API."""

import os
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient

# Dummy values so the suite needs no .env, and never reaches a paid provider
# when there is one. Set before any services import: Settings reads them once.
# Kept in step with services/worker/tests/conftest.py.
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-used-outside-tests-0123456789")
os.environ.setdefault("OPENROUTER_API_KEY", "test-openrouter-key")
os.environ.setdefault("DEEPL_API_KEY", "test-deepl-key")

from services.api.auth import require_project_key, security
from services.api.main import app
from services.api.progress import verify_progress_auth
from services.api.routers.segments import require_project_key_for_document
from services.shared.db import get_db


async def _noop_project_key(
    project_id: UUID,
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> None:
    return None


async def _noop_document_key(
    document_id: UUID,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db=Depends(get_db),
) -> None:
    return None


async def _noop_progress_auth(*args, **kwargs) -> None:
    return None


@pytest.fixture
def client():
    """Test client with authentication and rate limiting disabled."""
    app.dependency_overrides[require_project_key] = _noop_project_key
    app.dependency_overrides[require_project_key_for_document] = _noop_document_key
    app.dependency_overrides[verify_progress_auth] = _noop_progress_auth

    fake_valkey = MagicMock()
    fake_valkey.get.return_value = None
    fake_valkey.pipeline.return_value = fake_valkey
    fake_valkey.incr.return_value = None
    fake_valkey.expire.return_value = None
    fake_valkey.execute.return_value = None
    fake_valkey.ping.return_value = True

    # Patch Valkey client creation so tests never attempt a real network connection.
    with patch("services.api.middleware.valkey.from_url", return_value=fake_valkey), patch(
        "services.api.progress.valkey.from_url", return_value=fake_valkey
    ):
        yield TestClient(app)

    app.dependency_overrides.clear()
