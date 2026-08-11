"""DOCX export from translated segments."""

import os
from uuid import UUID

from docx import Document as DocxDocument
from sqlalchemy.orm import Session

from services.shared.models_db import Chapter, Document, Segment


class DocxExporter:
    def __init__(self, session: Session):
        self.session = session

    def export(self, document_id: UUID, output_path: str) -> str:
        document = (
            self.session.query(Document)
            .filter(Document.id == document_id)
            .first()
        )
        if not document:
            raise ValueError("Document not found")

        chapters = (
            self.session.query(Chapter)
            .filter(Chapter.document_id == document_id)
            .order_by(Chapter.index)
            .all()
        )

        doc = DocxDocument()

        for chapter in chapters:
            segments = (
                self.session.query(Segment)
                .filter(Segment.chapter_id == chapter.id)
                .order_by(Segment.index)
                .all()
            )

            # Headings are stored as segments so they get translated. Emit the
            # raw chapter title only for chapters parsed before that was true.
            has_heading_segment = any(
                (s.metadata_ or {}).get("style") == "heading" for s in segments
            )
            if chapter.title and not has_heading_segment:
                doc.add_heading(chapter.title, level=1)

            for segment in segments:
                text = segment.target_text or segment.source_text
                if (segment.metadata_ or {}).get("style") == "heading":
                    doc.add_heading(text, level=1)
                else:
                    doc.add_paragraph(text)

        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        doc.save(output_path)
        return output_path
