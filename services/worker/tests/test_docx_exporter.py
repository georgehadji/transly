"""Tests for DocxExporter.

Only the ORM query layer is faked here (session.query(...).filter(...)...);
DocxExporter.export() and python-docx itself run for real, so these prove
actual .docx files get written, not just that no exception was swallowed.
"""

import os
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from docx import Document as DocxDocument

from services.worker.exporters.docx_exporter import DocxExporter


@dataclass
class _FakeDocument:
    id: Any
    filename: str = "book.docx"


@dataclass
class _FakeChapter:
    id: Any
    document_id: Any
    index: int
    title: str | None = None


@dataclass
class _FakeSegment:
    id: Any
    chapter_id: Any
    index: int
    source_text: str
    target_text: str | None
    metadata_: dict | None = field(default_factory=dict)


class _FakeQuery:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *a, **k):
        return self

    def order_by(self, *a, **k):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None


class _FakeSession:
    def __init__(self, document, chapters, segments):
        self.document = document
        self.chapters = chapters
        self.segments = segments

    def query(self, model):
        name = model.__name__
        if name == "Document":
            return _FakeQuery([self.document])
        if name == "Chapter":
            return _FakeQuery(self.chapters)
        if name == "Segment":
            return _FakeQuery(self.segments)
        raise AssertionError(f"unexpected model {model}")


def _session_with_one_segment(target_text: str) -> _FakeSession:
    doc_id = uuid4()
    chapter_id = uuid4()
    document = _FakeDocument(id=doc_id)
    chapters = [
        _FakeChapter(id=chapter_id, document_id=doc_id, index=0, title="Chapter 1")
    ]
    segments = [
        _FakeSegment(
            id=uuid4(),
            chapter_id=chapter_id,
            index=0,
            source_text="Hello world.",
            target_text=target_text,
            metadata_={},
        )
    ]
    return _FakeSession(document, chapters, segments)


def test_export_with_a_bare_filename_does_not_crash(tmp_path, monkeypatch):
    """Proof-of-defect regression for E1: os.makedirs(os.path.dirname(path))
    raised FileNotFoundError when path had no directory component, because
    os.path.dirname("out.docx") == "" and os.makedirs("") is invalid."""
    monkeypatch.chdir(tmp_path)
    session = _session_with_one_segment("Bonjour le monde.")

    result = DocxExporter(session).export(session.document.id, "out.docx")

    assert result == "out.docx"
    assert os.path.isfile(tmp_path / "out.docx")


def test_export_with_a_directory_path_still_creates_it(tmp_path):
    """No-regression: the normal case (a path with a directory component)
    must still get that directory created."""
    session = _session_with_one_segment("Bonjour le monde.")
    output_path = str(tmp_path / "exports" / "out.docx")

    result = DocxExporter(session).export(session.document.id, output_path)

    assert result == output_path
    assert os.path.isfile(output_path)


def test_export_strips_xml_invalid_control_characters(tmp_path):
    """Proof-of-defect regression for E2: a single control character (e.g.
    \\x0b) anywhere in translated text used to raise ValueError from lxml
    and abort the entire export, not just that one segment."""
    session = _session_with_one_segment("Bonjour\x0ble monde.\x00")
    output_path = str(tmp_path / "out.docx")

    result = DocxExporter(session).export(session.document.id, output_path)

    assert os.path.isfile(result)
    doc = DocxDocument(result)
    paragraph_text = doc.paragraphs[-1].text
    assert "\x0b" not in paragraph_text
    assert "\x00" not in paragraph_text
    assert paragraph_text == "Bonjourle monde."


def test_export_leaves_ordinary_text_and_newlines_untouched(tmp_path):
    """Boundary: the sanitizer must only remove genuinely invalid control
    characters, not tab/newline (both valid in XML 1.0) or normal text."""
    session = _session_with_one_segment("Line one.\nLine two with a\ttab.")
    output_path = str(tmp_path / "out.docx")

    DocxExporter(session).export(session.document.id, output_path)

    doc = DocxDocument(output_path)
    assert doc.paragraphs[-1].text == "Line one.\nLine two with a\ttab."
