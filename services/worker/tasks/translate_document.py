"""Document translation background task."""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from uuid import UUID

from services.api.database import SyncSessionLocal
from services.api.models import Chapter, Document, GlossaryEntry, Project, Segment
from services.api.progress import publish_progress
from services.shared.constants import MAX_TRANSLATION_WORKERS
from services.worker.agents.pipeline import QAPipeline
from services.worker.celery_app import app as celery_app
from services.worker.router.classifier import SegmentClassifier
from services.worker.router.gateway import TranslationGateway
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
        tm = TranslationMemory(session)
        segment = session.query(Segment).filter(Segment.id == segment_id).first()
        if not segment or segment.status != "pending":
            return

        strategy = classifier.classify(
            segment.source_text,
            source_language,
            target_language,
        )

        tm_examples = tm.get_examples(
            project_id,
            segment.source_text,
            top_k=2,
        )

        result = gateway.translate(
            source_text=segment.source_text,
            source_lang=source_language,
            target_lang=target_language,
            provider=strategy.provider,
            model=strategy.model,
            glossary_terms=glossary_terms,
            tm_examples=tm_examples,
        )

        segment.target_text = result.text
        segment.model_used = result.model
        segment.cost = result.cost

        flags = qa_pipeline.run(
            segment.source_text,
            segment.target_text or "",
            source_language,
            target_language,
            glossary=glossary_terms,
        )
        segment.qa_flags = {
            "flags": [
                {"agent": f.agent, "severity": f.severity, "message": f.message}
                for f in flags
            ],
            "has_errors": any(f.severity == "error" for f in flags),
            "has_warnings": any(f.severity == "warning" for f in flags),
        }

        if flags and any(f.severity in ("error", "warning") for f in flags):
            segment.status = "qa_flagged"
        else:
            segment.status = "translated"
        session.commit()
