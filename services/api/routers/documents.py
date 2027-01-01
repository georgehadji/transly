"""Document upload and management routes."""

import asyncio
import logging
import os
import re
import shutil
import zipfile
from typing import BinaryIO
from uuid import UUID, uuid4

import magic
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.auth import require_project_key
from services.api.crud import create_document, get_document, get_project, list_documents
from services.shared.config import settings
from services.shared.db import SyncSessionLocal, get_db
from services.shared.models_db import Document
from services.worker.celery_app import app as celery_app
from services.worker.exporters.docx_exporter import DocxExporter

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/projects/{project_id}/documents",
    tags=["documents"],
    dependencies=[Depends(require_project_key)],
)


def _export_docx_sync(document_id: UUID, output_path: str) -> None:
    with SyncSessionLocal() as session:
        DocxExporter(session).export(document_id, output_path)


def _sanitize_filename(filename: str) -> str:
    """Strip path traversal and unsafe characters from an uploaded filename."""
    # Normalize both Unix and Windows path separators.
    base = filename.replace("\\", "/")
    base = os.path.basename(base)
    base = re.sub(r"[^\w.\-]", "_", base)
    base = re.sub(r"_+", "_", base)
    return base


ALLOWED_EXTENSIONS = {".docx", ".pdf"}
ALLOWED_MIME_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/pdf",
}

# Formats users commonly try that need converting first. A generic "unsupported
# file type" leaves them guessing, so name the conversion instead.
CONVERTIBLE_EXTENSIONS = {
    ".doc": "Legacy Word (.doc) files are not supported. Open the file in Word "
    "or LibreOffice and save it as .docx, then upload again.",
    ".odt": "OpenDocument (.odt) files are not supported. Save the file as "
    ".docx or export it to PDF, then upload again.",
    ".rtf": "Rich Text (.rtf) files are not supported. Save the file as .docx "
    "or export it to PDF, then upload again.",
}


def _has_expected_signature(file: BinaryIO, ext: str) -> bool:
    """Identify a file that libmagic reports only as application/octet-stream.

    That is its answer for anything unknown, but also for ordinary .docx files
    on older builds (the Windows one) and for a PDF with bytes before its header.
    """
    file.seek(0)
    if ext == ".pdf":
        return b"%PDF-" in file.read(1024)
    try:
        with zipfile.ZipFile(file) as archive:
            return any(name.startswith("word/") for name in archive.namelist())
    except zipfile.BadZipFile:
        return False


def _document_to_dict(document: Document) -> dict:
    return {
        "id": str(document.id),
        "project_id": str(document.project_id),
        "filename": document.filename,
        "status": document.status,
        "metadata": document.metadata_,
        "created_at": document.created_at.isoformat() if document.created_at else None,
        "updated_at": document.updated_at.isoformat() if document.updated_at else None,
    }


@router.get("")
async def list_documents_endpoint(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    project = await get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    docs = await list_documents(db, project_id)
    return [_document_to_dict(d) for d in docs]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    project_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> dict:
    project = await get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    original_filename = file.filename or "unnamed"
    safe_filename = _sanitize_filename(original_filename)
    ext = os.path.splitext(safe_filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        hint = CONVERTIBLE_EXTENSIONS.get(ext)
        detail = (
            f"Unsupported file type: {ext}. " f"Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )
        if hint:
            detail = f"{detail}. {hint}"
        raise HTTPException(status_code=400, detail=detail)

    file_size = file.size or 0
    if file_size > settings.max_upload_size_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large")

    detected_mime = magic.from_buffer(await file.read(2048), mime=True)
    if detected_mime not in ALLOWED_MIME_TYPES and not (
        detected_mime == "application/octet-stream" and _has_expected_signature(file.file, ext)
    ):
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file content type: {detected_mime}",
        )
    await file.seek(0)

    storage_dir = os.path.join(settings.storage_path, str(project_id))
    os.makedirs(storage_dir, exist_ok=True)
    file_path = os.path.join(storage_dir, f"{uuid4().hex}_{safe_filename}")

    try:
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception:
        logger.exception("Failed to save upload to %s", file_path)
        if os.path.exists(file_path):
            os.remove(file_path)
        raise HTTPException(status_code=500, detail="Failed to save file")
    finally:
        await file.close()

    document = await create_document(
        db,
        project_id=project_id,
        filename=original_filename,
        original_path=file_path,
        metadata={"size": file_size, "content_type": file.content_type},
    )

    # Enqueue parsing task
    celery_app.send_task(
        "services.worker.tasks.parse_document.parse_document",
        args=[str(document.id)],
    )

    return _document_to_dict(document)


@router.get("/{document_id}")
async def get_document_endpoint(
    project_id: UUID,
    document_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict:
    project = await get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    document = await get_document(db, document_id)
    if not document or document.project_id != project_id:
        raise HTTPException(status_code=404, detail="Document not found")

    return _document_to_dict(document)


@router.post("/{document_id}/translate", status_code=status.HTTP_202_ACCEPTED)
async def translate_document_endpoint(
    project_id: UUID,
    document_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict:
    project = await get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    document = await get_document(db, document_id)
    if not document or document.project_id != project_id:
        raise HTTPException(status_code=404, detail="Document not found")

    if document.status not in ("ready", "failed"):
        raise HTTPException(
            status_code=400,
            detail=f"Document must be ready or failed, currently {document.status}",
        )

    celery_app.send_task(
        "services.worker.tasks.translate_document.translate_document",
        args=[str(document.id)],
    )

    return {"message": "Translation started", "document_id": str(document_id)}


@router.post("/{document_id}/export")
async def export_document(
    project_id: UUID,
    document_id: UUID,
    db: AsyncSession = Depends(get_db),
):
    project = await get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    document = await get_document(db, document_id)
    if not document or document.project_id != project_id:
        raise HTTPException(status_code=404, detail="Document not found")

    output_dir = os.path.join(settings.storage_path, str(project_id), "exports")
    os.makedirs(output_dir, exist_ok=True)
    base_name = os.path.splitext(document.filename)[0]
    output_path = os.path.join(output_dir, f"{base_name}_translated_{uuid4().hex[:8]}.docx")

    # DocxExporter is fully synchronous; run it off the event loop so a
    # book-sized export doesn't stall every other request (including every
    # open SSE progress stream) for the duration of the export.
    await asyncio.to_thread(_export_docx_sync, document_id, output_path)

    return FileResponse(
        output_path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=os.path.basename(output_path),
    )
