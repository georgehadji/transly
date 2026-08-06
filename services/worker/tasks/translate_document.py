"""Document translation background task."""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from uuid import UUID

from services.api.config import settings
from services.api.database import SyncSessionLocal
from services.api.models import Chapter, Document, GlossaryEntry, Project, Segment
from services.api.progress import publish_progress
from services.shared.constants import MAX_TRANSLATION_WORKERS
from services.shared.models import tier_for
from services.shared.scripts import has_letters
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


class TranslationMemo:
    """Exact-duplicate short-circuit for one document run.

    Distinct from TranslationMemory, which is a fuzzy pgvector search that
    returns few-shot examples and still makes the call. This skips the call
    entirely when the identical source string has already been translated in
    this run - running heads, refrains, repeated formulae. On the Romanian
    memoir that is 123 of 2156 sends, 5%.

    Two threads racing on the same unseen text both miss and both translate;
    that wastes one call and is not worth a per-key lock to avoid.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._done: dict[str, dict] = {}

    def get(self, source_text: str) -> dict | None:
        with self._lock:
            return self._done.get(source_text)

    def put(self, source_text: str, payload: dict) -> None:
        with self._lock:
            self._done.setdefault(source_text, payload)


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
    memo = TranslationMemo()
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
                    memo=memo,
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
    memo: "TranslationMemo | None" = None,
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

        # Nothing with a letter in it needs a model. On the Romanian memoir
        # 241 of 2156 segments (11%) are page numbers, rule lines or a lone
        # full stop, and each was costing an embedding, a rerank, a
        # translation and two judge calls to hand back the digits it was
        # given. The QA agents then flagged the result, because a bare "2"
        # has no counterpart to check against.
        if not has_letters(segment.source_text):
            _finish_segment(
                segment,
                target_text=segment.source_text,
                model_used="skipped:no-letters",
                cost=0,
                qa_cost=0,
                flags=[],
                extra_metadata={"skipped": "no-letters"},
            )
            session.commit()
            return

        # Exact duplicate already translated in this run: reuse it rather than
        # paying for the same string twice. Cost is recorded as zero because
        # this segment did not spend anything; the first occurrence carries it.
        cached = memo.get(segment.source_text) if memo else None
        if cached:
            _finish_segment(
                segment,
                target_text=cached["target_text"],
                model_used=cached["model_used"],
                cost=0,
                qa_cost=0,
                flags=cached["flags"],
                extra_metadata={"deduplicated": True},
            )
            session.commit()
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

        extra_metadata: dict = {"timings_ms": timings}
        if escalation_meta["escalated"]:
            extra_metadata["escalated"] = True
            extra_metadata["models_used"] = escalation_meta["models_used"]

        _finish_segment(
            segment,
            target_text=result.text,
            model_used=result.model,
            cost=result.cost,
            qa_cost=qa_cost,
            flags=flags,
            extra_metadata=extra_metadata,
        )
        session.commit()

        # Recorded only after a successful commit, so a failed segment is not
        # remembered as a translation other segments can reuse.
        if memo is not None:
            memo.put(
                segment.source_text,
                {
                    "target_text": result.text,
                    "model_used": result.model,
                    "flags": flags,
                },
            )


def _finish_segment(
    segment: Segment,
    *,
    target_text: str | None,
    model_used: str,
    cost: int,
    qa_cost: int,
    flags: list[QAFlag],
    extra_metadata: dict | None = None,
) -> None:
    """Write a finished translation onto the segment row.

    Shared by the translated, skipped and deduplicated paths so all three
    agree on how status is derived from flags and how metadata is merged.
    """
    segment.target_text = target_text
    segment.model_used = model_used
    segment.cost = cost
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
    metadata.update(extra_metadata or {})
    segment.metadata_ = metadata

    if flags and any(f.severity in ("error", "warning") for f in flags):
        segment.status = "qa_flagged"
    else:
        segment.status = "translated"
