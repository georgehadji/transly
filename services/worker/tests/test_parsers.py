"""Tests for document parsers."""

import os
import tempfile

import fitz
import pytest
from docx import Document as DocxDocument

from services.worker.parsers.base import (
    Paragraph,
    merge_wrapped_lines,
    normalize_romanian_diacritics,
    repair_arabic_text,
    unwrap_hard_breaks,
)
from services.worker.parsers.parser_factory import ParserFactory
from services.worker.parsers.pdf_parser import (
    PdfParser,
    repeated_margin_blocks,
)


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
        assert any(
            "test paragraph" in p.text for ch in ast.chapters for p in ch.paragraphs
        )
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


def _block(text: str, y0: float, y1: float, page_height: float = 800.0) -> tuple:
    """A PyMuPDF-style block tuple: (x0, y0, x1, y1, text, no, type)."""
    return (50.0, y0, 700.0, y1, text, 0, 0)


def test_repeated_margin_blocks_drops_running_headers():
    """B1 regression: the Arabic book's output contained 22 header/page-number
    debris segments that were translated and billed. A top-band block repeating
    across most pages is a running header."""
    page_height = 800.0
    pages = [(page_height, [_block("شمسـي لـن تغيـب", 10, 30)]) for _ in range(6)] + [
        (page_height, [_block("بدون رأس", 10, 30)]) for _ in range(3)
    ]

    repeated = repeated_margin_blocks(pages)
    assert "شمسـي لـن تغيـب" in repeated
    # 3/9 = 33% is below the 40% threshold: not a running header.
    assert "بدون رأس" not in repeated


def test_repeated_margin_blocks_strips_page_numbers_before_comparing():
    """Page numbers vary; '9 المقدمة' and '12 المقدمة' must compare equal after
    normalisation, or the running header evades detection."""
    page_height = 800.0
    pages = [(page_height, [_block(f"{n} المقدمة", 10, 30)]) for n in range(8)] + [
        (page_height, [_block("متن", 200, 220)]) for _ in range(2)
    ]
    repeated = repeated_margin_blocks(pages)
    assert "المقدمة" in repeated


def test_repeated_margin_blocks_keeps_body_blocks_outside_the_band():
    """A short heading that repeats must NOT be dropped unless it sits in the
    top or bottom margin band - the mitigation the plan requires."""
    page_height = 800.0
    pages = [(page_height, [_block("الفصل الأول", 300, 320)]) for _ in range(10)]
    assert repeated_margin_blocks(pages) == set()


def test_repeated_margin_blocks_respects_the_threshold():
    page_height = 800.0
    pages = [(page_height, [_block("رأس", 10, 30)]) for _ in range(3)] + [
        (page_height, [_block("متن", 200, 220)]) for _ in range(7)
    ]
    # 3/10 = 30% < 40%: not a running header.
    assert repeated_margin_blocks(pages) == set()


def test_margin_band_is_required_on_both_counting_and_filtering():
    """B1: a repeated text must sit in the top/bottom band to be dropped - a
    body-block occurrence of the same text must never be removed for
    repeating."""
    from services.worker.parsers.pdf_parser import _in_margin_band

    page_height = 800.0
    # Top band (y0 < 80): candidate.
    assert _in_margin_band(_block("رأس", 10, 30), page_height) is True
    # Bottom band (y1 > 720): candidate.
    assert _in_margin_band(_block("تذييل", 750, 770), page_height) is True
    # Body: never a candidate, even if its text repeats.
    assert _in_margin_band(_block("الفصل الأول", 300, 320), page_height) is False
    assert _in_margin_band(_block("وسط", 400, 420), page_height) is False


def test_heading_detection_fires_for_script_without_case():
    """B3 regression: Arabic has no case, so `text.isupper()` never fired and a
    496-page book yielded 21 'chapters', most of them Latin bibliography lines.
    Font size relative to the page median must catch a real Arabic heading."""
    parser = PdfParser()
    text = "المقدمة"
    block = _block(text, 200, 220)
    # Body text uses the median size; the heading is clearly larger.
    assert (
        parser._is_likely_heading(text, block, font_size=24.0, median_font_size=14.0)
        is True
    )
    # Same text at body size is not a heading.
    assert (
        parser._is_likely_heading(text, block, font_size=14.0, median_font_size=14.0)
        is False
    )
    # Long text is never a heading regardless of size.
    assert (
        parser._is_likely_heading(
            " ".join(["كلمة"] * 60), block, font_size=24.0, median_font_size=14.0
        )
        is False
    )


def test_heading_detection_keeps_cased_signals():
    parser = PdfParser()
    block = _block("PROLOGOS", 200, 220)
    assert parser._is_likely_heading("ΠΡΟΛΟΓΟΣ", block) is True
    assert parser._is_likely_heading("Σημείωση:", block) is True


def _arabic_book_path() -> str:
    return os.path.join(
        os.path.dirname(__file__),
        "..",
        "..",
        "..",
        "Texts",
        "My Syn shall not fade (Final).pdf",
    )


@pytest.mark.skipif(
    not os.path.isfile(
        os.path.join(
            os.path.dirname(__file__),
            "..",
            "..",
            "..",
            "Texts",
            "My Syn shall not fade (Final).pdf",
        )
    ),
    reason="Arabic source book not present (gitignored)",
)
def test_arabic_book_running_headers_are_stripped():
    """B1 regression on the real book: the running book-title header
    ('12 Ο ήλιος δεν θα δύσει' in the observed output) must not become
    segments. 60 pages covers enough repetitions to cross the 40% threshold."""
    book = _arabic_book_path()
    parser = PdfParser()
    ast = parser.parse(book, max_pages=60)
    texts = [p.text for ch in ast.chapters for p in ch.paragraphs]

    # The observed defect: the book-title running header ('شمسي لن تغيب',
    # rendered as '12 Ο ήλιος δεν θα δύσει') became a translated, billed
    # segment. No short paragraph may carry it any more.
    assert not any("شمسـي" in t and len(t) < 30 for t in texts)

    # The filter must actually have fired on real pages, or the assertion
    # above would be vacuous.
    doc = fitz.open(book)
    pages = []
    for i, page in enumerate(doc):
        if i >= 60:
            break
        pages.append((page.rect.height, page.get_text("blocks")))
    doc.close()
    repeated = repeated_margin_blocks(pages)
    assert "شمسـي لـن تغيـب" in repeated


@pytest.mark.skipif(
    not os.path.isfile(
        os.path.join(
            os.path.dirname(__file__),
            "..",
            "..",
            "..",
            "Texts",
            "My Syn shall not fade (Final).pdf",
        )
    ),
    reason="Arabic source book not present (gitignored)",
)
def test_arabic_book_detects_arabic_headings():
    """B3 regression: Arabic headings must be detected at all, not just Latin
    bibliography lines."""
    from services.shared.scripts import script_matches_language

    parser = PdfParser()
    ast = parser.parse(_arabic_book_path(), max_pages=20)
    headings = [
        p.text for ch in ast.chapters for p in ch.paragraphs if p.style == "heading"
    ]
    assert any(script_matches_language(h, "ar") for h in headings)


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


def test_unwrap_hard_breaks_rejoins_a_wrapped_sentence():
    """PyMuPDF returns one block per page with a newline at every visual line,
    so the break sits inside a single paragraph where merge_wrapped_lines
    cannot reach it."""
    text = "Un gardian se aseza cu dosul pe cap,\nunul pe spate, unul pe mijloc."
    assert unwrap_hard_breaks(text) == (
        "Un gardian se aseza cu dosul pe cap, unul pe spate, unul pe mijloc."
    )


def test_unwrap_hard_breaks_keeps_complete_sentences_apart():
    text = "Prima propozitie este completa.\nA doua incepe aici."
    assert unwrap_hard_breaks(text) == text


def test_unwrap_hard_breaks_keeps_a_break_before_a_capital():
    """A capital opening the next line is the signal that it is a new
    sentence or a heading, not the tail of the previous one."""
    text = "fara punctuatie la final\nAcesta Incepe Cu Majuscula"
    assert unwrap_hard_breaks(text) == text


def test_unwrap_hard_breaks_leaves_tabular_rows_alone():
    """Tabs mean table or contents rows, where the break is structural."""
    text = "Capitolul unu\t3\ncapitolul doi\t7"
    assert unwrap_hard_breaks(text) == text


def test_unwrap_hard_breaks_is_a_noop_without_newlines():
    assert unwrap_hard_breaks("o singura linie") == "o singura linie"
    assert unwrap_hard_breaks("") == ""


def test_normalize_romanian_diacritics_rewrites_cedilla_to_comma_below():
    """Legacy Romanian typesetting uses cedilla s/t; the correct letters are
    the comma-below forms. Same-looking glyphs, different codepoints, so the
    TM and glossary otherwise fail to match a word against itself."""
    assert normalize_romanian_diacritics("şurcanu ţara") == "șurcanu țara"
    assert normalize_romanian_diacritics("ŞTEFAN ŢARA") == "ȘTEFAN ȚARA"


def test_normalize_romanian_diacritics_leaves_correct_text_untouched():
    correct = "și țara ăâî"
    assert normalize_romanian_diacritics(correct) == correct


def test_unwrap_hard_breaks_rejoins_caseless_scripts():
    """Hangul, Han, Arabic and Hebrew letters are all category Lo, so a test
    for lowercase alone makes this a no-op for exactly the languages whose
    PDFs need it most. The Korean book yielded 13 usable segments out of 120
    pages before caseless letters were allowed to open a continuation."""
    korean = "예수께서 그들에게 이르시되\n내가 진실로 너희에게 말하노라"
    assert unwrap_hard_breaks(korean) == (
        "예수께서 그들에게 이르시되 내가 진실로 너희에게 말하노라"
    )


def test_unwrap_hard_breaks_still_respects_terminal_punctuation_when_caseless():
    """Allowing caseless letters must not make the join unconditional."""
    korean = "예수께서 그들에게 이르시되.\n내가 진실로 너희에게 말하노라"
    assert unwrap_hard_breaks(korean) == korean
