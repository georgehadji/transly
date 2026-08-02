"""Text-based PDF parser."""

import os

import fitz  # pymupdf

from services.worker.parsers.base import (
    Chapter,
    DocumentAST,
    DocumentParser,
    Paragraph,
    repair_arabic_text,
)


class PdfParser(DocumentParser):
    def supports(self, file_path: str) -> bool:
        return os.path.splitext(file_path)[1].lower() == ".pdf"

    def parse(self, file_path: str) -> DocumentAST:
        doc = fitz.open(file_path)
        ast = DocumentAST(
            title=os.path.basename(file_path),
            metadata={"source": "pdf", "page_count": doc.page_count},
        )
        current_chapter = Chapter(title="Document", index=0)

        for page_idx, page in enumerate(doc):
            blocks = page.get_text("blocks")
            for block in blocks:
                text = repair_arabic_text(block[4].strip())
                if not text:
                    continue

                is_heading = self._is_likely_heading(text, block)
                if is_heading and current_chapter.paragraphs:
                    ast.chapters.append(current_chapter)
                    current_chapter = Chapter(
                        title=text,
                        index=len(ast.chapters),
                        metadata={"page": page_idx + 1},
                    )
                    # Keep the heading as a paragraph too: chapter.title is
                    # structural metadata and never gets translated, so a
                    # title-only heading would export in the source language.
                    current_chapter.paragraphs.append(
                        Paragraph(
                            text=text,
                            style="heading",
                            index=0,
                            metadata={"page": page_idx + 1, "bbox": block[:4]},
                        )
                    )
                else:
                    current_chapter.paragraphs.append(
                        Paragraph(
                            text=text,
                            style="heading" if is_heading else "body",
                            index=len(current_chapter.paragraphs),
                            metadata={"page": page_idx + 1, "bbox": block[:4]},
                        )
                    )

        if current_chapter.paragraphs or current_chapter.title:
            ast.chapters.append(current_chapter)

        if not ast.chapters:
            ast.chapters.append(Chapter(title="Document", index=0))

        doc.close()
        return ast

    def _is_likely_heading(self, text: str, block: tuple) -> bool:
        """Heuristic for detecting headings in PDF blocks."""
        if len(text) > 120:
            return False
        if text.isupper():
            return True
        if text.endswith(":") and len(text) < 60:
            return True
        # PyMuPDF block[3] is font size if available in dict mode
        return False
