"""Document parsing background task."""

from uuid import UUID

from services.api.progress import publish_progress
from services.shared.db import SyncSessionLocal
from services.shared.models_db import Chapter as ChapterModel
from services.shared.models_db import Document
from services.shared.models_db import Project as ProjectModel
from services.shared.models_db import Segment as SegmentModel
from services.worker.celery_app import app as celery_app
from services.worker.parsers.base import normalize_romanian_diacritics
from services.worker.parsers.parser_factory import ParserFactory
from services.worker.parsers.segmenter import Segmenter


@celery_app.task(bind=True, max_retries=3)
def parse_document(self, document_id: str) -> dict:
    """Parse a document and create chapters/segments."""
    with SyncSessionLocal() as session:
        document = (
            session.query(Document).filter(Document.id == UUID(document_id)).first()
        )
        if not document:
            publish_progress(
                document_id, {"type": "error", "message": "Document not found"}
            )
            return {"error": "Document not found"}

        try:
            publish_progress(document_id, {"type": "status", "status": "parsing"})
            document.status = "parsing"
            session.commit()

            ast = ParserFactory.parse(document.original_path)
            segmenter = Segmenter()

            # Source-language repairs that a parser cannot make on its own,
            # because the file does not say what language it is in.
            source_language = (
                session.query(ProjectModel.source_language)
                .filter(ProjectModel.id == document.project_id)
                .scalar()
            )
            normalize = (
                normalize_romanian_diacritics
                if source_language == "ro"
                else lambda text: text
            )

            total_segments = 0
            for chapter_idx, chapter in enumerate(ast.chapters):
                chapter_model = ChapterModel(
                    document_id=document.id,
                    title=chapter.title,
                    index=chapter_idx,
                    metadata_=chapter.metadata,
                )
                session.add(chapter_model)
                session.flush()

                segment_idx = 0
                for para in chapter.paragraphs:
                    segments = segmenter.split_paragraph(normalize(para.text))
                    for segment_text in segments:
                        segment_model = SegmentModel(
                            chapter_id=chapter_model.id,
                            source_text=segment_text,
                            target_text=None,
                            status="pending",
                            index=segment_idx,
                            metadata_={
                                "paragraph_index": para.index,
                                "style": para.style,
                            },
                        )
                        session.add(segment_model)
                        segment_idx += 1
                        total_segments += 1

            # A scanned PDF parses without error and yields nothing: every page
            # is an image, so the document would go "ready" with zero segments
            # and the upload would look successful. Fail it with a message that
            # names the actual cause. Returning rather than raising is
            # deliberate - the except path retries, and no number of retries
            # will put a text layer into a scan.
            if total_segments == 0:
                message = (
                    "No text could be extracted from this document. If it is a "
                    "scanned PDF, its pages are images and need OCR before "
                    "Transly can read them."
                )
                document.status = "failed"
                session.commit()
                publish_progress(document_id, {"type": "error", "message": message})
                return {
                    "document_id": document_id,
                    "status": "failed",
                    "error": message,
                }

            document.status = "ready"
            session.commit()

            publish_progress(
                document_id,
                {"type": "status", "status": "ready", "total_segments": total_segments},
            )

            return {
                "document_id": document_id,
                "status": "ready",
                "chapters": len(ast.chapters),
                "total_segments": total_segments,
            }
        except Exception as exc:
            document.status = "failed"
            session.commit()
            publish_progress(document_id, {"type": "error", "message": str(exc)})
            raise self.retry(exc=exc, countdown=60)
