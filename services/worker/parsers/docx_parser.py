"""DOCX parser."""

import os

from docx import Document as DocxDocument

from services.worker.parsers.base import (
    Chapter,
    DocumentAST,
    DocumentParser,
    Paragraph,
    merge_wrapped_lines,
)


class DocxParser(DocumentParser):
    def supports(self, file_path: str) -> bool:
        return os.path.splitext(file_path)[1].lower() == ".docx"

    def parse(self, file_path: str) -> DocumentAST:
        doc = DocxDocument(file_path)
        ast = DocumentAST(title=None, metadata={"source": "docx"})
        current_chapter = Chapter(title="Document", index=0)

        for idx, para in enumerate(doc.paragraphs):
            text = para.text.strip()
            if not text:
                continue

            style = para.style.name.lower() if para.style else "body"
            is_heading = style.startswith("heading") or style.startswith("title")

            if is_heading and current_chapter.paragraphs:
                ast.chapters.append(current_chapter)
                current_chapter = Chapter(
                    title=text,
                    index=len(ast.chapters),
                    metadata={"style": style},
                )
                # Keep the heading as a paragraph too: chapter.title is
                # structural metadata and never gets translated, so a
                # title-only heading would export in the source language.
                current_chapter.paragraphs.append(
                    Paragraph(
                        text=text,
                        style="heading",
                        index=idx,
                        metadata={"style": style},
                    )
                )
            else:
                current_chapter.paragraphs.append(
                    Paragraph(
                        text=text,
                        style="heading" if is_heading else "body",
                        index=idx,
                        metadata={"style": style},
                    )
                )

        if current_chapter.paragraphs or current_chapter.title:
            ast.chapters.append(current_chapter)

        # If no chapters were created, wrap everything in one chapter
        if not ast.chapters:
            ast.chapters.append(Chapter(title="Document", index=0))

        # Documents written with manual line breaks give one paragraph per
        # visual line; rejoin those so each segment is a whole sentence.
        for chapter in ast.chapters:
            chapter.paragraphs = merge_wrapped_lines(chapter.paragraphs)

        return ast
