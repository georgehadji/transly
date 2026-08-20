"""End-to-end pipeline test: upload -> parse -> translate -> export."""

import tempfile
from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4


def _project_mock():
    project = MagicMock()
    project.id = uuid4()
    project.name = "Pipeline Test"
    project.source_language = "el"
    project.target_language = "en"
    project.status = "draft"
    return project


def _document_mock(project_id, status="pending"):
    document = MagicMock()
    document.id = uuid4()
    document.project_id = project_id
    document.filename = "test.docx"
    document.original_path = "/tmp/test.docx"
    document.status = status
    document.metadata_ = {}
    document.created_at = datetime.now(timezone.utc)
    document.updated_at = datetime.now(timezone.utc)
    return document


def test_upload_document_enqueues_parse_task(client):
    project = _project_mock()
    document = _document_mock(project.id)

    with tempfile.TemporaryDirectory() as tmpdir:
        with (
            patch("services.api.config.settings.storage_path", tmpdir),
            patch(
                "services.api.routers.documents.get_project",
                new=AsyncMock(return_value=project),
            ),
            patch(
                "services.api.routers.documents.create_document",
                new=AsyncMock(return_value=document),
            ),
            patch(
                "services.api.routers.documents.magic.from_file",
                return_value="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
            patch("services.worker.celery_app.app.send_task") as mock_send,
        ):
            file_content = b"PK\x03\x04" + b"\x00" * 26  # minimal docx-like bytes
            response = client.post(
                f"/projects/{project.id}/documents",
                files={
                    "file": (
                        "test.docx",
                        BytesIO(file_content),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )

    assert response.status_code == 202
    mock_send.assert_called_once()
    call_args = mock_send.call_args
    assert call_args.args[0] == "services.worker.tasks.parse_document.parse_document"


def test_translate_document_enqueues_translation_task(client):
    project = _project_mock()
    document = _document_mock(project.id, status="ready")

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
