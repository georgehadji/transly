"""Base parser interface."""

import re
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

# A paragraph ending in any of these is a finished thought, not a wrapped line.
_SENTENCE_ENDINGS = ".!?;:·…"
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
    """
    if not text:
        return text
    return _REVERSED_LAM_ALEF.sub("ال\\1", text)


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

    return unicodedata.category(next_text[0]) == "Ll"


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
