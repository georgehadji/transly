"""Tests for SECRET_KEY validation and cross-project listing access.

Both guard the same weakness. Project API keys are HMAC-SHA256 over the project
id keyed by SECRET_KEY, and GET /projects/{id} hands a key back so a lost one
can be recovered. That recovery is only meant to work for someone who already
knows the project id, so a public listing of every id turned it into a way to
read every project's documents and segments without any credential.
"""

import pytest
from pydantic import ValidationError

from services.api.auth import derive_project_key
from services.api.config import (
    MIN_SECRET_KEY_LENGTH,
    PLACEHOLDER_SECRET_KEYS,
    Settings,
)


def _settings(**overrides) -> Settings:
    # _env_file=None so a developer's real .env cannot mask a failure here.
    return Settings(_env_file=None, **overrides)


@pytest.mark.parametrize("placeholder", sorted(PLACEHOLDER_SECRET_KEYS))
def test_placeholder_secret_key_is_rejected(placeholder):
    with pytest.raises(ValidationError, match="placeholder"):
        _settings(secret_key=placeholder)


def test_short_secret_key_is_rejected():
    with pytest.raises(ValidationError, match="at least"):
        _settings(secret_key="x" * (MIN_SECRET_KEY_LENGTH - 1))


def test_strong_secret_key_is_accepted():
    value = "x" * MIN_SECRET_KEY_LENGTH
    assert _settings(secret_key=value).secret_key == value


def test_admin_api_key_defaults_to_unset():
    # Unset is the safe default: cross-project listing stays disabled. Asserted
    # on the field default rather than an instance, since a developer's .env
    # legitimately sets one and would mask the check.
    assert Settings.model_fields["admin_api_key"].default is None


def test_project_keys_change_when_the_secret_changes(monkeypatch):
    from uuid import uuid4

    from services.api import auth

    project_id = uuid4()
    monkeypatch.setattr(auth.settings, "secret_key", "a" * MIN_SECRET_KEY_LENGTH)
    first = derive_project_key(project_id)
    monkeypatch.setattr(auth.settings, "secret_key", "b" * MIN_SECRET_KEY_LENGTH)
    assert derive_project_key(project_id) != first


def test_listing_projects_is_404_when_no_admin_key_is_configured(client, monkeypatch):
    from services.api import auth

    monkeypatch.setattr(auth.settings, "admin_api_key", None)
    assert client.get("/projects").status_code == 404


def test_listing_projects_rejects_a_missing_or_wrong_admin_key(client, monkeypatch):
    from services.api import auth

    monkeypatch.setattr(auth.settings, "admin_api_key", "correct-admin-key")

    assert client.get("/projects").status_code == 401
    wrong = client.get("/projects", headers={"Authorization": "Bearer nope"})
    assert wrong.status_code == 403


def test_listing_projects_allows_the_configured_admin_key(client, monkeypatch):
    from unittest.mock import AsyncMock, patch

    from services.api import auth

    monkeypatch.setattr(auth.settings, "admin_api_key", "correct-admin-key")
    with patch(
        "services.api.routers.projects.list_projects", new=AsyncMock(return_value=[])
    ):
        ok = client.get(
            "/projects", headers={"Authorization": "Bearer correct-admin-key"}
        )
    assert ok.status_code == 200
