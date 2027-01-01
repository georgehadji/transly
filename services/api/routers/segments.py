"""Segment editor API routes."""

import asyncio
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.auth import security, verify_project_key
from services.api.crud import get_document
from services.shared.db import SyncSessionLocal, get_db
from services.shared.models_db import Chapter, Segment, SegmentFeedback
from services.shared.schemas import SegmentStatus
from services.worker.translation_memory import TranslationMemory

MAX_TARGET_TEXT_LENGTH = 10_000


class SegmentUpdate(BaseModel):
    target_text: str | None = Field(None, max_length=MAX_TARGET_TEXT_LENGTH)
    status: SegmentStatus | None = None


def _add_to_translation_memory_sync(
    *, project_id: UUID, source_text: str, target_text: str, model_used: str
) -> None:
    with SyncSessionLocal() as tm_session:
        TranslationMemory(tm_session).add(
            project_id=project_id,
            source_text=source_text,
            target_text=target_text,
            model_used=model_used,
            approved=True,
        )


async def require_project_key_for_document(
    document_id: UUID,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Verify the bearer token matches the project that owns the document."""
    document = await get_document(db, document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    verify_project_key(document.project_id, credentials)


router = APIRouter(
    prefix="/documents/{document_id}/segments",
    tags=["segments"],
    dependencies=[Depends(require_project_key_for_document)],
)

logger = logging.getLogger(__name__)


class SegmentResponse(BaseModel):
    id: UUID
    chapter_id: UUID
    source_text: str
    target_text: str | None
    status: str
    index: int
    model_used: str | None
    qa_flags: dict | None

    # model_used is API contract; pydantic reserves the model_ prefix.
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())


@router.get("", response_model=list[SegmentResponse])
async def list_segments(
    document_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> list[SegmentResponse]:
    document = await get_document(db, document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    result = await db.execute(
        select(Segment)
        .join(Chapter, Segment.chapter_id == Chapter.id)
        .where(Chapter.document_id == document_id)
        .order_by(Chapter.index, Segment.index)
    )
    segments = result.scalars().all()
    return [SegmentResponse.model_validate(s) for s in segments]


@router.patch("/{segment_id}", response_model=SegmentResponse)
async def update_segment(
    document_id: UUID,
    segment_id: UUID,
    update: SegmentUpdate,
    db: AsyncSession = Depends(get_db),
) -> SegmentResponse:
    document = await get_document(db, document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    result = await db.execute(
        select(Segment)
        .join(Chapter, Segment.chapter_id == Chapter.id)
        .where(Segment.id == segment_id)
        .where(Chapter.document_id == document_id)
    )
    segment = result.scalar_one_or_none()
    if not segment:
        raise HTTPException(status_code=404, detail="Segment not found")

    original_target = segment.target_text
    original_status = segment.status

    if update.target_text is not None:
        segment.target_text = update.target_text
    if update.status is not None:
        segment.status = update.status

    await db.commit()
    await db.refresh(segment)

    # Record feedback for self-learning
    actions: list[str] = []
    if update.target_text is not None and update.target_text != original_target:
        actions.append("edit")
    if update.status is not None and update.status != original_status:
        actions.append(update.status)

    for action in actions:
        if action in ("approved", "rejected", "edit"):
            feedback = SegmentFeedback(
                segment_id=segment.id,
                project_id=document.project_id,
                model_used=segment.model_used,
                original_target=original_target,
                corrected_target=segment.target_text,
                action=action,
                source_length=len(segment.source_text),
                target_length=len(segment.target_text or ""),
            )
            db.add(feedback)
            await db.commit()

    # Add approved segments to translation memory. TranslationMemory.add makes
    # an embedding API call, so it runs off the event loop - otherwise every
    # segment approval blocks the whole API on that network round trip.
    if segment.status == "approved" and segment.target_text:
        try:
            await asyncio.to_thread(
                _add_to_translation_memory_sync,
                project_id=document.project_id,
                source_text=segment.source_text,
                target_text=segment.target_text,
                model_used=segment.model_used or "human",
            )
        except Exception:
            logger.exception("Failed to add approved segment to translation memory")

    return SegmentResponse.model_validate(segment)
