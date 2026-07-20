"""Dashboard metrics routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.auth import require_project_key
from services.api.crud import get_project
from services.api.database import get_db
from services.api.models import Chapter, Document, Segment, SegmentFeedback

router = APIRouter(
    prefix="/projects/{project_id}/dashboard",
    tags=["dashboard"],
    dependencies=[Depends(require_project_key)],
)


class DashboardResponse(BaseModel):
    project_id: UUID
    total_segments: int
    segments_by_status: dict[str, int]
    total_cost_milli_cents: int
    cost_by_model: dict[str, int]
    qa_flags_by_severity: dict[str, int]
    qa_flags_by_agent: dict[str, int]
    model_performance: dict[str, dict[str, int]]
    documents: list[dict]


@router.get("", response_model=DashboardResponse)
async def get_dashboard(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> DashboardResponse:
    project = await get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    # Segment stats
    status_counts = await db.execute(
        select(Segment.status, func.count(Segment.id))
        .join(Chapter, Segment.chapter_id == Chapter.id)
        .join(Document, Chapter.document_id == Document.id)
        .where(Document.project_id == project_id)
        .group_by(Segment.status)
    )
    segments_by_status = {status: count for status, count in status_counts.all()}

    total_segments = sum(segments_by_status.values())

    # Cost stats
    cost_by_model = await db.execute(
        select(Segment.model_used, func.coalesce(func.sum(Segment.cost), 0))
        .join(Chapter, Segment.chapter_id == Chapter.id)
        .join(Document, Chapter.document_id == Document.id)
        .where(Document.project_id == project_id)
        .where(Segment.model_used.isnot(None))
        .group_by(Segment.model_used)
    )
    cost_by_model_dict = {model or "unknown": int(cost) for model, cost in cost_by_model.all()}
    total_cost = sum(cost_by_model_dict.values())

    # QA flags
    segments_with_flags = await db.execute(
        select(Segment.qa_flags)
        .join(Chapter, Segment.chapter_id == Chapter.id)
        .join(Document, Chapter.document_id == Document.id)
        .where(Document.project_id == project_id)
        .where(Segment.qa_flags.isnot(None))
    )

    severity_counts: dict[str, int] = {}
    agent_counts: dict[str, int] = {}
    for row in segments_with_flags.all():
        flags = row[0].get("flags", [])
        for flag in flags:
            severity = flag.get("severity", "info")
            agent = flag.get("agent", "unknown")
            severity_counts[severity] = severity_counts.get(severity, 0) + 1
            agent_counts[agent] = agent_counts.get(agent, 0) + 1

    # Model performance from feedback
    feedback_rows = await db.execute(
        select(SegmentFeedback.model_used, SegmentFeedback.action, func.count(SegmentFeedback.id))
        .where(SegmentFeedback.project_id == project_id)
        .group_by(SegmentFeedback.model_used, SegmentFeedback.action)
    )

    model_performance: dict[str, dict[str, int]] = {}
    for model, action, count in feedback_rows.all():
        model_key = model or "unknown"
        if model_key not in model_performance:
            model_performance[model_key] = {}
        model_performance[model_key][action] = count

    # Document list with segment counts
    doc_stats = await db.execute(
        select(
            Document.id,
            Document.filename,
            Document.status,
            func.count(Segment.id).label("segment_count"),
        )
        .outerjoin(Chapter, Document.id == Chapter.document_id)
        .outerjoin(Segment, Chapter.id == Segment.chapter_id)
        .where(Document.project_id == project_id)
        .group_by(Document.id, Document.filename, Document.status)
        .order_by(Document.created_at.desc())
    )
    documents = [
        {
            "id": str(doc_id),
            "filename": filename,
            "status": status,
            "segment_count": segment_count,
        }
        for doc_id, filename, status, segment_count in doc_stats.all()
    ]

    return DashboardResponse(
        project_id=project_id,
        total_segments=total_segments,
        segments_by_status=segments_by_status,
        total_cost_milli_cents=total_cost,
        cost_by_model=cost_by_model_dict,
        qa_flags_by_severity=severity_counts,
        qa_flags_by_agent=agent_counts,
        model_performance=model_performance,
        documents=documents,
    )
