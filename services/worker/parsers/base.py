"""Base parser interface."""

import re
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from services.shared.scripts import script_matches_language

# A paragraph ending in any of these is a finished thought, not a wrapped line.
#
# The CJK and Arabic terminals are not decoration. Chinese ends sentences with
# the ideographic full stop, never an ASCII period, so without them every
# Chinese line reads as unfinished and unwrap_hard_breaks welds genuinely
# separate sentences into one. Arabic uses ؟ and ؛ the same way.
_SENTENCE_ENDINGS = ".!?;:·…" + "。！？；：" + "۔؟؛"
# Closing punctuation that may trail the sentence ending.
_TRAILING = "\"'»”’)]}"


@dataclass
class Paragraph:
    text: str
    style: str = "body"
    index: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Chapter:
    title: str | None = None
    index: int = 0
    paragraphs: list[Paragraph] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentAST:
    title: str | None = None
    chapters: list[Chapter] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


# Some PDFs carry a defective text layer for Arabic: the lam-alef ligature is
# decomposed in visual rather than logical order, so the alef lands before the
# LAM instead of after it, turning "الأبيض" into "األبيض".
#
# Only the word-initial definite article is repaired. Anchoring to a word start
# keeps the plain-alef case safe: inside a word, ALEF+ALEF+LAM is how two words
# look when a space went missing ("هذا الكتاب" -> "هذاالكتاب"), and swapping
# there would corrupt them. Mid-word ligatures are left alone because ALEF+LAM
# is also the ordinary spelling of the article and cannot be told apart.
_REVERSED_LAM_ALEF = re.compile(r"(?<!\S)ا([اآأإ])ل")

# A sentence-final stop that a defective RTL text layer placed at the visual
# start of the line. The character after the mark must be a letter, so a
# legitimately elided line ("...قال") or ".NET-style" text never matches.
_LEADING_BIDI_MARK = re.compile(r"^([.؟!،])(.)", re.S)


def _repair_leading_bidi_mark(line: str) -> str:
    """Move a displaced terminal mark from the start of an RTL line to its end.

    65 of 194 Arabic-book paragraphs came out beginning with a stray
    ".Ο Γερμανός που θέλησε...": extraction placed the RTL sentence-final stop
    at the visual start, and the translator rendered it faithfully. The mark
    is moved to the end only when all of these hold:
    - the line is genuinely RTL (Arabic script present) - so Latin text such
      as ".NET Framework" is never touched,
    - a terminal mark opens the line and is followed by a letter (an ellipsis
      "...word" has a second dot, not a letter, and is left alone),
    - the line does not already end in terminal punctuation, in which case the
      leading mark is a duplicate and this rule stays silent.
    """
    if not script_matches_language(line, "ar"):
        return line

    indent = line[: len(line) - len(line.lstrip())]
    body = line[len(indent) :]
    match = _LEADING_BIDI_MARK.match(body)
    if not match:
        return line

    mark, following = match.group(1), match.group(2)
    if not unicodedata.category(following).startswith("L"):
        return line

    rest = body[1:]
    if rest.rstrip()[-1:] in _SENTENCE_ENDINGS:
        return line

    return indent + rest.rstrip() + mark


def repair_arabic_text(text: str) -> str:
    """Undo the reversed lam-alef seen in defective Arabic PDF text layers.

    The rewrite is restricted to a sequence that cannot occur in valid Arabic,
    so correctly extracted text - and any non-Arabic text - passes through
    untouched.

    These documents also split words at diacritics when justified, but that is
    deliberately NOT repaired here: vocalised Arabic ends words on case-ending
    diacritics all the time, so "space after a harakat" cannot distinguish a
    spurious split from a real word boundary. Collapsing those spaces welds
    genuine words together ("شعوبُ البحر" -> "شعوبُالبحر").

    The same extraction also displaces sentence-final stops to the visual
    start of RTL lines; that is repaired per line (see _repair_leading_bidi_mark).
    """
    if not text:
        return text
    text = _REVERSED_LAM_ALEF.sub("ال\\1", text)
    return "\n".join(_repair_leading_bidi_mark(line) for line in text.split("\n"))


def _is_wrapped_continuation(previous: Paragraph, nxt: Paragraph) -> bool:
    """Is `nxt` the rest of a sentence that `previous` broke off mid-way?

    Only a narrow, high-confidence case qualifies: the previous line stops
    without any sentence-ending punctuation and the next one opens with a
    lowercase letter. Anything ambiguous is left alone, because wrongly
    joining two real paragraphs is worse than leaving a wrap in place.
    """
    if previous.style == "heading" or nxt.style == "heading":
        return False

    prev_text = previous.text.rstrip()
    next_text = nxt.text.lstrip()
    if not prev_text or not next_text:
        return False

    # Tabs mean tabular or table-of-contents rows, where line breaks are
    # structural rather than accidental.
    if "\t" in previous.text or "\t" in nxt.text:
        return False

    if prev_text.rstrip(_TRAILING)[-1:] in _SENTENCE_ENDINGS:
        return False

    # Trailing page numbers also indicate a contents entry.
    if prev_text[-1:].isdigit():
        return False

    return _opens_a_continuation(next_text[0])


# Romanian is written with comma-below s and t (U+0219 / U+021B). Legacy
# encodings, older fonts and most pre-Unicode-5.2 typesetting use the cedilla
# forms (U+015F / U+0163) instead. They render almost identically but are
# different codepoints, so "şurcanu" and "șurcanu" are two distinct strings to
# the TM's pgvector lookup, the glossary, and QA's consistency check - the same
# word silently fails to match itself.
#
# This is gated on the source language rather than applied everywhere because
# Turkish uses the cedilla forms correctly; running it over Turkish would be
# corruption, not repair.
_ROMANIAN_CEDILLA_TO_COMMA = str.maketrans(
    {
        "ş": "ș",
        "Ş": "Ș",
        "ţ": "ț",
        "Ţ": "Ț",
    }
)


def normalize_romanian_diacritics(text: str) -> str:
    """Rewrite Romanian cedilla letters to their correct comma-below forms."""
    return text.translate(_ROMANIAN_CEDILLA_TO_COMMA) if text else text


def _opens_a_continuation(first_char: str) -> bool:
    """Can `first_char` begin the tail of an interrupted sentence?

    A lowercase letter is the reliable signal, but only cased scripts have
    one. Hangul, Han, Arabic and Hebrew letters are all category Lo, so a
    test for Ll alone silently makes every wrapped-line repair a no-op for
    exactly the languages whose PDFs need it most - the Korean book yielded 13
    usable segments out of 120 pages before this was allowed through.

    Uppercase stays excluded: in a cased script a capital marks a new sentence
    or a heading, which is the case the repair must not touch.
    """
    category = unicodedata.category(first_char)
    return category == "Ll" or category == "Lo"


def unwrap_hard_breaks(text: str) -> str:
    """Rejoin lines *within* one block that a hard wrap split mid-sentence.

    merge_wrapped_lines solves the same problem one level up, between adjacent
    Paragraphs, which is the shape DOCX produces. PyMuPDF instead returns one
    block per page with a newline at every visual line, so the break sits
    inside a single Paragraph and merge_wrapped_lines never sees it.

    Left in place these breaks are not cosmetic. SegmentClassifier._is_complex
    treats more than three newlines as complexity, so a hard-wrapped paragraph
    is routed to the expensive strong model and skipped past DeepL because of
    how the page was typeset rather than what it says.

    The join rule is deliberately the same narrow one _is_wrapped_continuation
    uses: only when the line stops without sentence-ending punctuation and the
    next opens lowercase. Blank lines are real paragraph boundaries and are
    preserved, so genuine structure survives.
    """
    if not text or "\n" not in text:
        return text

    lines = text.split("\n")
    out: list[str] = [lines[0]]
    for line in lines[1:]:
        previous = out[-1].rstrip()
        nxt = line.lstrip()
        joinable = (
            previous
            and nxt
            and "\t" not in previous
            and "\t" not in nxt
            and previous.rstrip(_TRAILING)[-1:] not in _SENTENCE_ENDINGS
            and not previous[-1:].isdigit()
            and _opens_a_continuation(nxt[0])
        )
        if joinable:
            out[-1] = f"{previous} {nxt}"
        else:
            out.append(line)
    return "\n".join(out)


def merge_wrapped_lines(paragraphs: list[Paragraph]) -> list[Paragraph]:
    """Rejoin paragraphs that are really one sentence split by a hard break.

    Documents authored with manual line breaks yield one Paragraph per visual
    line. Left alone, each fragment is translated without the rest of its
    sentence, which both degrades output and trips the QA agents.
    """
    merged: list[Paragraph] = []
    for para in paragraphs:
        if merged and _is_wrapped_continuation(merged[-1], para):
            previous = merged[-1]
            merged[-1] = Paragraph(
                text=f"{previous.text.rstrip()} {para.text.lstrip()}",
                style=previous.style,
                index=previous.index,
                metadata=previous.metadata,
            )
        else:
            merged.append(para)
    return merged


class DocumentParser(ABC):
    @abstractmethod
    def parse(self, file_path: str) -> DocumentAST:
        """Parse a file and return the document AST."""
        raise NotImplementedError

    @abstractmethod
    def supports(self, file_path: str) -> bool:
        """Return True if this parser can handle the file."""
        raise NotImplementedError
