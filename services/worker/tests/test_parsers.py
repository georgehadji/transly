"""Tests for document parsers."""

import os
import tempfile

import pytest
from docx import Document as DocxDocument

from services.worker.parsers.base import (
    Paragraph,
    merge_wrapped_lines,
    repair_arabic_text,
)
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


def _body(text: str, index: int = 0) -> Paragraph:
    return Paragraph(text=text, style="body", index=index)


def test_merge_wrapped_lines_rejoins_a_split_sentence():
    paragraphs = [
        _body("Ἀπαγορεύεται ἡ ἀναδημοσίευση μέρους ἢ ὅλου τοῦ κειμένου", 0),
        _body("στὸ πρωτότυπο ἢ σὲ μετάφραση, καθὼς καὶ τῶν διακοσμητικῶν", 1),
        _body("στοιχείων, χωρὶς τὴν γραπτὴ ἄδεια τοῦ Ἱεροῦ Ἡσυχαστηρίου.", 2),
    ]
    merged = merge_wrapped_lines(paragraphs)
    assert len(merged) == 1
    assert merged[0].text.endswith("Ἡσυχαστηρίου.")
    assert "κειμένου στὸ πρωτότυπο" in merged[0].text


def test_merge_wrapped_lines_keeps_complete_sentences_apart():
    paragraphs = [
        _body("Η μετάφραση είναι μια τέχνη.", 0),
        _body("ο ήλιος έδυε πάνω από τη θάλασσα.", 1),
    ]
    assert len(merge_wrapped_lines(paragraphs)) == 2


def test_merge_wrapped_lines_leaves_headings_and_contents_rows_alone():
    # Heading followed by lowercase body must not absorb the body.
    heading = Paragraph(text="ΠΡΟΛΟΓΟΣ", style="heading", index=0)
    assert len(merge_wrapped_lines([heading, _body("κείμενο εδώ", 1)])) == 2

    # Table-of-contents rows use tabs and page numbers, not wrapped prose.
    toc = [
        _body("ΛΟΓΟΙ Α’ - ΜΕ ΠΟΝΟ ΚΑΙ ΑΓΑΠΗ\t2", 0),
        _body("στὴν ἐποχή μας\t16", 1),
    ]
    assert len(merge_wrapped_lines(toc)) == 2


def test_repair_arabic_fixes_reversed_lam_alef():
    # Extracted as ALEF + ALEF-HAMZA + LAM; correct is ALEF + LAM + ALEF-HAMZA.
    broken = "األبيض"
    assert repair_arabic_text(broken) == "الأبيض"

    broken_below = "اإلنجيل"
    assert repair_arabic_text(broken_below) == "الإنجيل"

    # The same reversal happens with a plain alef: الانفتاح -> االنفتاح.
    assert repair_arabic_text("من االنفتاح") == "من الانفتاح"


def test_repair_arabic_only_touches_word_initial_sequences():
    # Two words run together by a missing space also read ALEF+ALEF+LAM.
    # Swapping there would corrupt them, so only word starts are repaired.
    assert repair_arabic_text("هذاالكتاب") == "هذاالكتاب"


def test_repair_arabic_preserves_word_boundaries_after_diacritics():
    # A space following a case-ending diacritic is a real word boundary in
    # vocalised Arabic; collapsing it would weld two words together.
    assert repair_arabic_text("شعوبُ البحر") == "شعوبُ البحر"
    assert repair_arabic_text("الرّ وم") == "الرّ وم"


def test_repair_arabic_leaves_correct_text_alone():
    correct = "الأبيض"
    assert repair_arabic_text(correct) == correct
    assert repair_arabic_text("من الب") == "من الب"
    assert repair_arabic_text("Greek and English text.") == "Greek and English text."
    assert repair_arabic_text("") == ""


def test_parser_factory_unsupported():
    path = tempfile.mktemp(suffix=".xyz")
    open(path, "w").close()
    try:
        with pytest.raises(ValueError):
            ParserFactory.parse(path)
    finally:
        os.remove(path)
