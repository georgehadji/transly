"""Tests for document parsers."""

import os
import tempfile

import pytest
from docx import Document as DocxDocument

from services.worker.parsers.parser_factory import ParserFactory


def create_test_docx(text: str) -> str:
    path = tempfile.mktemp(suffix=".docx")
    doc = DocxDocument()
    doc.add_heading("Chapter 1", level=1)
    doc.add_paragraph(text)
    doc.save(path)
    return path


def test_docx_parser():
    text = "This is a test paragraph. It has two sentences."
    path = create_test_docx(text)
    try:
        ast = ParserFactory.parse(path)
        assert len(ast.chapters) >= 1
        assert any("test paragraph" in p.text for ch in ast.chapters for p in ch.paragraphs)
    finally:
        os.remove(path)


def test_parser_factory_unsupported():
    path = tempfile.mktemp(suffix=".xyz")
    open(path, "w").close()
    try:
        with pytest.raises(ValueError):
            ParserFactory.parse(path)
    finally:
        os.remove(path)
