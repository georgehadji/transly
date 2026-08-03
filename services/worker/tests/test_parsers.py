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


def test_placeholder_chapter_title_never_reaches_the_ast():
    """C2 regression: parsers seeded `current_chapter = Chapter(title="Document")`
    for pre-heading front matter, and the exporter rendered "Document" as a
    heading in exported files."""
    path = create_test_docx("Some front matter before any heading.")
    try:
        ast = ParserFactory.parse(path)
        assert all(ch.title != "Document" for ch in ast.chapters)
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


def test_repair_arabic_moves_displaced_terminal_marks_to_the_end():
    """B2 regression: 34% of the Arabic book's output paragraphs began with a
    stray sentence-final stop (".Ο Γερμανός που θέλησε"), because extraction
    placed the RTL stop at the visual start."""
    cases = {
        # Leading mark followed by a letter, no terminal punctuation at the
        # end: the mark belongs at the end.
        ".قال الشيخ إن الروم أهل كتاب": "قال الشيخ إن الروم أهل كتاب.",
        "؟هل أنت متأكد": "هل أنت متأكد؟",
        "!يا ليت الشباب يعود": "يا ليت الشباب يعود!",
        "،ثم مضى في طريقه": "ثم مضى في طريقه،",
        # Leading whitespace must be preserved.
        "  .قال وكأنه يستعيد": "  قال وكأنه يستعيد.",
    }
    for broken, expected in cases.items():
        assert repair_arabic_text(broken) == expected, f"{broken!r} -> {expected!r}"


def test_repair_arabic_leaves_legitimate_leading_punctuation_alone():
    # A line that legitimately starts with an ellipsis: the second character
    # is a dot, not a letter, so the rule must not fire.
    assert repair_arabic_text("...قال الرجل") == "...قال الرجل"
    # A line that already ends in terminal punctuation: the leading mark is a
    # duplicate and moving it would produce "...."  corruption.
    assert repair_arabic_text(".قال الرجل.") == ".قال الرجل."
    # A leading mark followed by a digit or space is not the defect.
    assert repair_arabic_text(". 12: القسم") == ". 12: القسم"
    assert repair_arabic_text(".!").strip() == ".!"


def test_repair_arabic_never_touches_latin_lines():
    # ".NET Framework" begins with a dot followed by a letter but is not RTL;
    # the rule must not rewrite it.
    assert repair_arabic_text(".NET Framework 4.5") == ".NET Framework 4.5"
    assert repair_arabic_text("The sun will not set.") == "The sun will not set."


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
