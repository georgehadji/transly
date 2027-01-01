"""Uploads must be bounded and type-checked before they reach storage."""

import io
import os
import zipfile
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import docx
import pytest
from fastapi import FastAPI, File, UploadFile
from fastapi.testclient import TestClient

from services.api.middleware import BodySizeLimitMiddleware


def _docx_bytes() -> bytes:
    buffer = io.BytesIO()
    docx.Document().save(buffer)
    return buffer.getvalue()


def _zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.txt", "not a word document")
    return buffer.getvalue()


@pytest.fixture
def upload(client, tmp_path):
    """Post a file to the real route; returns (response, files left in storage)."""
    project = MagicMock(id=uuid4())
    document = MagicMock(id=uuid4(), project_id=project.id, filename="f", status="pending")
    document.metadata_ = {}
    document.created_at = document.updated_at = None

    def _upload(filename: str, content: bytes):
        with (
            patch("services.shared.config.settings.storage_path", str(tmp_path)),
            patch("services.shared.config.settings.max_upload_size_mb", 1),
            patch(
                "services.api.routers.documents.get_project", new=AsyncMock(return_value=project)
            ),
            patch(
                "services.api.routers.documents.create_document",
                new=AsyncMock(return_value=document),
            ),
            patch("services.api.task_queue.celery_client.send_task"),
        ):
            response = client.post(
                f"/projects/{project.id}/documents", files={"file": (filename, content)}
            )
        return response, [f for _, _, files in os.walk(tmp_path) for f in files]

    return _upload


@pytest.mark.parametrize(
    "filename, content",
    [
        ("book.docx", _docx_bytes()),
        ("book.pdf", b"%PDF-1.7\n%%EOF"),
        # Readers accept bytes before the header; libmagic calls it octet-stream.
        ("book.pdf", b"\x00\x01\x02\r\n%PDF-1.7\n%%EOF"),
    ],
    ids=["docx", "pdf", "pdf-with-leading-bytes"],
)
def test_real_documents_are_stored_intact(upload, tmp_path, filename, content):
    response, stored = upload(filename, content)
    assert response.status_code == 202, response.text
    assert len(stored) == 1
    assert next(tmp_path.rglob(stored[0])).read_bytes() == content


@pytest.mark.parametrize(
    "filename, content",
    [
        ("book.docx", _zip_bytes()),
        ("book.docx", b"\x00\x01\x02\x03" * 512),
        ("book.pdf", b"\x00\x01\x02\x03" * 512),
        ("book.pdf", b""),
    ],
    ids=["zip-as-docx", "junk-as-docx", "junk-as-pdf", "empty"],
)
def test_disguised_files_are_rejected_and_never_stored(upload, filename, content):
    response, stored = upload(filename, content)
    assert response.status_code == 400
    assert stored == []


def test_file_over_the_configured_limit_is_rejected_and_never_stored(upload):
    response, stored = upload("book.pdf", b"%PDF-1.7\n" + b"x" * (1024 * 1024))
    assert response.status_code == 413
    assert stored == []


def test_failed_write_leaves_no_partial_file_and_hides_the_cause(upload):
    def _half_write(source, target):
        target.write(b"partial")
        raise OSError("No space left on device: /secret/path")

    with patch("services.api.routers.documents.shutil.copyfileobj", _half_write):
        response, stored = upload("book.pdf", b"%PDF-1.7\n%%EOF")
    assert response.status_code == 500
    assert "secret" not in response.text
    assert stored == []


def test_oversized_body_is_cut_off_while_it_arrives():
    """The parser spools the body to disk before the handler or auth runs."""
    app = FastAPI()
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=10_000)
    handler_ran = []

    @app.post("/")
    async def _route(file: UploadFile = File(...)):
        handler_ran.append(True)

    chunks_sent = []

    def _endless_upload():
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="f"\r\n\r\n'
        for _ in range(100):
            chunks_sent.append(1)
            yield b"x" * 1000
        yield b"\r\n--b--\r\n"

    client = TestClient(app)
    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    # A generator body has no Content-Length, so the limit cannot rely on one.
    response = client.post("/", content=_endless_upload(), headers=headers)
    assert response.status_code == 413
    assert handler_ran == []

    assert client.post("/", files={"file": ("f", b"x" * 1000)}).status_code == 200
