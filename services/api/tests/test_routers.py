"""Tests for API routers."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from services.api.routers.documents import (
    ALLOWED_EXTENSIONS,
    CONVERTIBLE_EXTENSIONS,
    _sanitize_filename,
)


def _project_mock(**overrides):
    project = MagicMock()
    defaults = {
        "id": uuid4(),
        "name": "Test Project",
        "description": None,
        "source_language": "el",
        "target_language": "en",
        "status": "draft",
        "api_key": None,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    defaults.update(overrides)
    for key, value in defaults.items():
        setattr(project, key, value)
    return project


def _document_mock(**overrides):
    document = MagicMock()
    defaults = {
        "id": uuid4(),
        "project_id": uuid4(),
        "filename": "test.docx",
        "status": "pending",
        "metadata_": {},
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    defaults.update(overrides)
    for key, value in defaults.items():
        setattr(document, key, value)
    return document


def test_list_projects(client, monkeypatch):
    # Listing every project needs the admin key; see test_auth_hardening.py.
    from services.api import auth

    monkeypatch.setattr(auth.settings, "admin_api_key", "test-admin-key")
    project = _project_mock()
    with patch(
        "services.api.routers.projects.list_projects",
        new=AsyncMock(return_value=[project]),
    ):
        response = client.get(
            "/projects", headers={"Authorization": "Bearer test-admin-key"}
        )
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["name"] == "Test Project"


def test_create_project(client):
    project = _project_mock()
    with patch(
        "services.api.routers.projects.create_project",
        new=AsyncMock(return_value=project),
    ):
        response = client.post(
            "/projects",
            json={
                "name": "New Project",
                "source_language": "el",
                "target_language": "en",
            },
        )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Test Project"
    assert "api_key" in data


def test_get_project(client):
    project = _project_mock()
    with patch(
        "services.api.routers.projects.get_project", new=AsyncMock(return_value=project)
    ):
        response = client.get(f"/projects/{project.id}")
    assert response.status_code == 200
    assert response.json()["id"] == str(project.id)


def test_list_documents(client):
    project = _project_mock()
    document = _document_mock(project_id=project.id)
    with (
        patch(
            "services.api.routers.documents.get_project",
            new=AsyncMock(return_value=project),
        ),
        patch(
            "services.api.routers.documents.list_documents",
            new=AsyncMock(return_value=[document]),
        ),
    ):
        response = client.get(f"/projects/{project.id}/documents")
    assert response.status_code == 200, response.text
    data = response.json()
    assert len(data) == 1
    assert data[0]["filename"] == "test.docx"


def test_get_document_not_found(client):
    project = _project_mock()
    with (
        patch(
            "services.api.routers.documents.get_project",
            new=AsyncMock(return_value=project),
        ),
        patch(
            "services.api.routers.documents.get_document",
            new=AsyncMock(return_value=None),
        ),
    ):
        response = client.get(f"/projects/{project.id}/documents/{uuid4()}")
    assert response.status_code == 404


def test_sanitize_filename_strips_path_traversal():
    assert _sanitize_filename("../../etc/passwd") == "passwd"
    assert _sanitize_filename("my file.docx") == "my_file.docx"
    # Both slash styles are treated as path separators.
    assert _sanitize_filename("a/b\\c.docx") == "c.docx"
    assert _sanitize_filename("a/b/c.docx") == "c.docx"


def test_legacy_doc_extension_gets_a_conversion_hint():
    # A bare "unsupported file type" leaves users stuck; .doc is common enough
    # (Word 97-2003) that the error should say what to do about it.
    assert ".doc" in CONVERTIBLE_EXTENSIONS
    hint = CONVERTIBLE_EXTENSIONS[".doc"]
    assert ".docx" in hint
    assert ".doc" not in ALLOWED_EXTENSIONS


def test_convertible_extensions_are_not_also_allowed():
    # Anything with a conversion hint must genuinely be rejected, or the hint
    # would contradict the upload actually succeeding.
    assert not (set(CONVERTIBLE_EXTENSIONS) & ALLOWED_EXTENSIONS)


def test_translate_document_endpoint_triggers_task(client):
    project = _project_mock()
    document = _document_mock(project_id=project.id, status="ready")
    with (
        patch(
            "services.api.routers.documents.get_project",
            new=AsyncMock(return_value=project),
        ),
        patch(
            "services.api.routers.documents.get_document",
            new=AsyncMock(return_value=document),
        ),
        patch("services.worker.celery_app.app.send_task") as mock_send,
    ):
        response = client.post(
            f"/projects/{project.id}/documents/{document.id}/translate"
        )
    assert response.status_code == 202
    mock_send.assert_called_once()


def test_translate_document_endpoint_wrong_status(client):
    project = _project_mock()
    document = _document_mock(project_id=project.id, status="translating")
    with (
        patch(
            "services.api.routers.documents.get_project",
            new=AsyncMock(return_value=project),
        ),
        patch(
            "services.api.routers.documents.get_document",
            new=AsyncMock(return_value=document),
        ),
    ):
        response = client.post(
            f"/projects/{project.id}/documents/{document.id}/translate"
        )
    assert response.status_code == 400


def test_create_project_rejects_unsupported_language(client):
    response = client.post(
        "/projects",
        # "xx" rather than a real language code: both fr and de were once
        # this test's example and both later became supported, silently
        # turning a rejection test into an acceptance test. A code with no
        # ISO-639-1 meaning can't be promoted out from under this test.
        json={"name": "Bad Project", "source_language": "xx", "target_language": "en"},
    )
    assert response.status_code == 422


def test_create_project_rejects_same_source_and_target(client):
    response = client.post(
        "/projects",
        json={"name": "Bad Project", "source_language": "el", "target_language": "el"},
    )
    assert response.status_code == 422


def test_create_project_accepts_swedish_and_arabic(client):
    project = _project_mock(source_language="sv", target_language="ar")
    with patch(
        "services.api.routers.projects.create_project",
        new=AsyncMock(return_value=project),
    ):
        response = client.post(
            "/projects",
            json={"name": "SV to AR", "source_language": "sv", "target_language": "ar"},
        )
    assert response.status_code == 201
    data = response.json()
    assert data["source_language"] == "sv"
    assert data["target_language"] == "ar"
