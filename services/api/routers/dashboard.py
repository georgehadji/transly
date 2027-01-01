"""Dashboard metrics routes."""

import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.auth import require_project_key
from services.api.crud import get_project
from services.shared.db import get_db
from services.shared.models_db import (
    Chapter,
    Document,
    GlossaryEntry,
    Segment,
    SegmentFeedback,
)

router = APIRouter(
    prefix="/projects/{project_id}/dashboard",
    tags=["dashboard"],
    dependencies=[Depends(require_project_key)],
)


class DashboardResponse(BaseModel):
    # model_performance is API contract; pydantic reserves the model_ prefix.
    model_config = ConfigDict(protected_namespaces=())

    project_id: UUID
    total_segments: int
    segments_by_status: dict[str, int]
    total_cost_milli_cents: int
    total_qa_cost_milli_cents: int
    cost_by_model: dict[str, int]
    qa_flags_by_severity: dict[str, int]
    qa_flags_by_agent: dict[str, int]
    model_performance: dict[str, dict[str, int]]
    documents: list[dict]
    terminology_variance: list[dict]


def extract_rendering(target_text: str, expected_term: str, max_length: int = 200) -> str:
    """The target-side rendering of a glossary term within one segment.

    When the expected glossary translation appears in the target, that is the
    rendering. Otherwise the segment demonstrably rendered the term some other
    way, and the rendering is the target text itself (trimmed) so the reviewer
    sees what was actually produced - turning the invisible variance (الروم as
    Ρωμαίοι ×15, Ρώμη ×13, Ρομ, ...) into a reviewable list.
    """
    if expected_term and expected_term in target_text:
        return expected_term
    trimmed = target_text.strip()
    if not trimmed:
        return ""
    return trimmed if len(trimmed) <= max_length else trimmed[:max_length] + "…"


def collect_targets_for_terms(
    terms: set[str], segments: list[tuple[str, str]]
) -> dict[str, list[str]]:
    """The targets of the segments whose source contains each term, ignoring case."""
    folded = [(source.casefold(), target) for source, target in segments]
    return {
        term: [target for source, target in folded if term.casefold() in source] for term in terms
    }


def build_terminology_variance(
    entries: list[GlossaryEntry],
    targets_for_term: dict[str, list[str]],
) -> list[dict]:
    """Per glossary term, the distinct target renderings and their counts.

    `targets_for_term` maps a source term to the target texts of the segments
    that contained it. Pure and testable; the endpoint only collects the data.
    """
    report = []
    for entry in entries:
        targets = targets_for_term.get(entry.source_term, [])
        renderings: dict[str, int] = {}
        for target in targets:
            rendering = extract_rendering(target, entry.target_term)
            if not rendering:
                continue
            renderings[rendering] = renderings.get(rendering, 0) + 1
        report.append(
            {
                "source_term": entry.source_term,
                "target_term": entry.target_term,
                "total_segments": len(targets),
                "renderings": renderings,
            }
        )
    return report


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

    # QA judge spend (D1): kept separate from translation cost so "what did
    # translation cost" stays answerable.
    qa_cost_row = await db.execute(
        select(func.coalesce(func.sum(Segment.qa_cost), 0))
        .join(Chapter, Segment.chapter_id == Chapter.id)
        .join(Document, Chapter.document_id == Document.id)
        .where(Document.project_id == project_id)
    )
    total_qa_cost = int(qa_cost_row.scalar_one())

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
        select(
            SegmentFeedback.model_used,
            SegmentFeedback.action,
            func.count(SegmentFeedback.id),
        )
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

    # Terminology variance (C3): the Arabic book's central term came out as
    # Ρωμαίοι ×15, Ρώμη ×13, Ρωμαίων ×8 plus Ρομ/Ρόμ, and nothing surfaced it.
    # For each glossary term, collect the distinct renderings and their counts.
    glossary_entries = (
        (await db.execute(select(GlossaryEntry).where(GlossaryEntry.project_id == project_id)))
        .scalars()
        .all()
    )

    targets_for_term: dict[str, list[str]] = {}
    if terms := {entry.source_term for entry in glossary_entries if entry.source_term}:
        # One fetch matched in Python. A query per term scanned the whole project
        # each time: 3.5 s against 0.2 s for 50 terms and 10,000 segments.
        segments = await db.execute(
            select(Segment.source_text, Segment.target_text)
            .join(Chapter, Segment.chapter_id == Chapter.id)
            .join(Document, Chapter.document_id == Document.id)
            .where(Document.project_id == project_id)
            .where(Segment.target_text != "")
        )
        # Off the event loop: the matching grows with glossary times project size.
        targets_for_term = await asyncio.to_thread(
            collect_targets_for_terms, terms, [tuple(row) for row in segments.all()]
        )

    terminology_variance = build_terminology_variance(glossary_entries, targets_for_term)

    return DashboardResponse(
        project_id=project_id,
        total_segments=total_segments,
        segments_by_status=segments_by_status,
        total_cost_milli_cents=total_cost,
        total_qa_cost_milli_cents=total_qa_cost,
        cost_by_model=cost_by_model_dict,
        qa_flags_by_severity=severity_counts,
        qa_flags_by_agent=agent_counts,
        model_performance=model_performance,
        documents=documents,
        terminology_variance=terminology_variance,
    )
