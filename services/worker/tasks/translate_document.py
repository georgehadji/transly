"""Document translation background task."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from uuid import UUID

from services.api.config import settings
from services.api.database import SyncSessionLocal
from services.api.models import Chapter, Document, GlossaryEntry, Project, Segment
from services.api.progress import publish_progress
from services.shared.constants import MAX_TRANSLATION_WORKERS
from services.shared.models import tier_for
from services.worker.agents.base import QAFlag
from services.worker.agents.pipeline import QAPipeline
from services.worker.celery_app import app as celery_app
from services.worker.router.classifier import SegmentClassifier
from services.worker.router.escalation import (
    EscalateOnQaError,
    EscalationPolicy,
    NoEscalation,
    is_better_flags,
)
from services.worker.router.gateway import TranslationGateway, TranslationResult
from services.worker.translation_memory import TranslationMemory

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, max_retries=3)
def translate_document(self, document_id: str) -> dict:
    """Translate all pending segments of a document."""
    classifier = SegmentClassifier()
    gateway = TranslationGateway()
    qa_pipeline = QAPipeline()

    with SyncSessionLocal() as session:
        document = (
            session.query(Document)
            .filter(Document.id == UUID(document_id))
            .first()
        )
        if not document:
            return {"error": "Document not found"}

        project = session.query(Project).filter(Project.id == document.project_id).first()
        if not project:
            publish_progress(document_id, {"type": "error", "message": "Project not found"})
            return {"error": "Project not found"}

        publish_progress(document_id, {"type": "status", "status": "translating"})
        document.status = "translating"
        session.commit()

        try:
            glossary_entries = (
                session.query(GlossaryEntry)
                .filter(GlossaryEntry.project_id == project.id)
                .all()
            )
            glossary_terms = [
                {"source": e.source_term, "target": e.target_term}
                for e in glossary_entries
            ]

            chapter_ids = [
                ch.id
                for ch in session.query(Chapter).filter(Chapter.document_id == document.id).all()
            ]
            segments = (
                session.query(Segment)
                .filter(Segment.chapter_id.in_(chapter_ids))
                .filter(Segment.status == "pending")
                .all()
            )
            total = len(segments)

            if total == 0:
                document.status = "reviewing"
                session.commit()
                publish_progress(
                    document_id,
                    {"type": "status", "status": "reviewing", "segments_translated": 0},
                )
                return {
                    "document_id": document_id,
                    "status": "reviewing",
                    "segments_translated": 0,
                }
        except Exception as exc:
            document.status = "failed"
            session.commit()
            publish_progress(document_id, {"type": "error", "message": str(exc)})
            raise self.retry(exc=exc, countdown=60)

    # Translate segments with bounded concurrency. Each worker uses its own DB
    # session so the shared SQLAlchemy session is not passed across threads.
    completed = 0
    try:
        with ThreadPoolExecutor(max_workers=MAX_TRANSLATION_WORKERS) as executor:
            futures = {
                executor.submit(
                    _translate_segment,
                    segment_id=segment.id,
                    project_id=project.id,
                    source_language=project.source_language,
                    target_language=project.target_language,
                    glossary_terms=glossary_terms,
                    classifier=classifier,
                    gateway=gateway,
                    qa_pipeline=qa_pipeline,
                ): segment.id
                for segment in segments
            }

            for future in as_completed(futures):
                segment_id = futures[future]
                try:
                    future.result()
                    completed += 1
                except Exception as exc:
                    logger.exception("Failed to translate segment %s", segment_id)
                    publish_progress(
                        document_id,
                        {"type": "error", "message": f"Segment {segment_id}: {exc}"},
                    )

                publish_progress(
                    document_id,
                    {
                        "type": "progress",
                        "current": completed,
                        "total": total,
                    },
                )
    except Exception as exc:
        with SyncSessionLocal() as session:
            document = session.query(Document).filter(Document.id == UUID(document_id)).first()
            if document:
                document.status = "failed"
                session.commit()
        publish_progress(document_id, {"type": "error", "message": str(exc)})
        raise self.retry(exc=exc, countdown=60)

    with SyncSessionLocal() as session:
        document = session.query(Document).filter(Document.id == UUID(document_id)).first()
        if document:
            document.status = "reviewing"
            session.commit()

    publish_progress(
        document_id,
        {"type": "status", "status": "reviewing", "segments_translated": total},
    )

    return {
        "document_id": document_id,
        "status": "reviewing",
        "segments_translated": total,
    }


def translate_with_escalation(
    *,
    run_translate: callable,
    run_qa: callable,
    policy: EscalationPolicy,
    strong_model: str,
    initial_model: str,
) -> tuple[TranslationResult, list[QAFlag], int, dict]:
    """Translate, QA, and retranslate on the strong tier when the policy fires.

    Returns (result, flags, qa_cost, meta) where meta records whether the
    segment was escalated and which models were used, so the dashboard can
    show what escalation bought. `qa_cost` counts every judge call made
    (escalation runs QA twice), while `flags` are the kept result's.
    """
    initial = run_translate(initial_model)
    flags, qa_cost = run_qa(initial)
    meta = {"escalated": False, "models_used": [initial.model]}

    if policy.should_escalate(flags, attempt=0):
        escalated = run_translate(strong_model)
        escalated_flags, escalated_qa_cost = run_qa(escalated)
        qa_cost += escalated_qa_cost
        if is_better_flags(escalated_flags, flags):
            result = escalated
            flags = escalated_flags
        else:
            result = initial
        meta = {
            "escalated": True,
            "models_used": [initial.model, escalated.model],
        }
    else:
        result = initial

    return result, flags, qa_cost, meta


def _translate_segment(
    segment_id: UUID,
    project_id: UUID,
    source_language: str,
    target_language: str,
    glossary_terms: list[dict],
    classifier: SegmentClassifier,
    gateway: TranslationGateway,
    qa_pipeline: QAPipeline,
) -> None:
    """Translate a single segment in its own session and thread."""
    with SyncSessionLocal() as session:
        policy: EscalationPolicy = (
            EscalateOnQaError() if settings.escalation_enabled else NoEscalation()
        )
        tm = TranslationMemory(session)
        segment = session.query(Segment).filter(Segment.id == segment_id).first()
        if not segment or segment.status != "pending":
            return

        # D2: each stage's elapsed milliseconds land in Segment.metadata_ so
        # which of the ~5 round trips dominates a document is answerable
        # without grepping worker logs by hand.
        timings: dict[str, float] = {}

        started = time.perf_counter()
        tm_candidates = tm.search(
            project_id,
            segment.source_text,
            top_k=4,
        )
        timings["embed"] = round((time.perf_counter() - started) * 1000, 1)

        # A3: the closest approved match is a routing input - a nearly solved
        # segment goes to the cheap tier regardless of complexity.
        tm_distance = min(
            (c["distance"] for c in tm_candidates),
            default=None,
        )

        strategy = classifier.classify(
            segment.source_text,
            source_language,
            target_language,
            tm_distance=tm_distance,
        )

        started = time.perf_counter()
        tm_examples = tm.rerank(segment.source_text, tm_candidates, top_n=2)
        timings["rerank"] = round((time.perf_counter() - started) * 1000, 1)

        # A2: translate -> QA -> escalate on QA error -> QA again. Each stage
        # is timed inside the closures so the QA round trips are not folded
        # into "translate" when escalation fires.
        def run_translate(model: str) -> TranslationResult:
            stage_started = time.perf_counter()
            result = gateway.translate(
                source_text=segment.source_text,
                source_lang=source_language,
                target_lang=target_language,
                provider=strategy.provider,
                model=model,
                glossary_terms=glossary_terms,
                tm_examples=tm_examples,
            )
            timings["translate"] = (
                timings.get("translate", 0.0)
                + (time.perf_counter() - stage_started) * 1000
            )
            return result

        def run_qa(result: TranslationResult) -> tuple[list[QAFlag], int]:
            stage_started = time.perf_counter()
            flags, cost = qa_pipeline.run(
                segment.source_text,
                result.text or "",
                source_language,
                target_language,
                glossary=glossary_terms,
            )
            timings["qa"] = (
                timings.get("qa", 0.0) + (time.perf_counter() - stage_started) * 1000
            )
            return flags, cost

        result, flags, qa_cost, escalation_meta = translate_with_escalation(
            run_translate=run_translate,
            run_qa=run_qa,
            policy=policy,
            strong_model=tier_for(source_language, target_language).strong,
            initial_model=strategy.model,
        )
        timings = {key: round(value, 1) for key, value in timings.items()}

        segment.target_text = result.text
        segment.model_used = result.model
        segment.cost = result.cost
        segment.qa_cost = qa_cost

        segment.qa_flags = {
            "flags": [
                {"agent": f.agent, "severity": f.severity, "message": f.message}
                for f in flags
            ],
            "has_errors": any(f.severity == "error" for f in flags),
            "has_warnings": any(f.severity == "warning" for f in flags),
        }

        metadata = dict(segment.metadata_ or {})
        metadata["timings_ms"] = timings
        if escalation_meta["escalated"]:
            metadata["escalated"] = True
            metadata["models_used"] = escalation_meta["models_used"]
        segment.metadata_ = metadata

        if flags and any(f.severity in ("error", "warning") for f in flags):
            segment.status = "qa_flagged"
        else:
            segment.status = "translated"
        session.commit()
