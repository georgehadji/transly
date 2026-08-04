"""Text-based PDF parser."""

import os
import re
import statistics
from collections import Counter

import fitz  # pymupdf

from services.worker.parsers.base import (
    Chapter,
    DocumentAST,
    DocumentParser,
    Paragraph,
    repair_arabic_text,
    unwrap_hard_breaks,
)

# B1: a block must sit in the top or bottom margin band of its page to count
# as a running-header/footer candidate, not merely repeat.
_MARGIN_BAND_FRACTION = 0.10
# B1: a candidate whose normalised text repeats on this share of pages is a
# running header/footer and is dropped.
_REPEAT_THRESHOLD = 0.40
# B3: a block whose dominant font size is at least this multiple of the page
# median is treated as a heading even when the script has no case.
_HEADING_FONT_RATIO = 1.15


def _normalise_margin_text(text: str) -> str:
    """Digits out, whitespace collapsed - page numbers vary page to page, so
    '9 المقدمة' and '12 المقدمة' must compare equal."""
    return re.sub(r"\s+", " ", re.sub(r"\d+", "", text)).strip()


def _in_margin_band(block: tuple, page_height: float) -> bool:
    """Is this block in the top or bottom margin band of its page?"""
    y0, y1 = block[1], block[3]
    top_band = y0 < page_height * _MARGIN_BAND_FRACTION
    bottom_band = y1 > page_height * (1 - _MARGIN_BAND_FRACTION)
    return top_band or bottom_band


def repeated_margin_blocks(
    pages: list[tuple[float, list]],
    repeat_threshold: float = _REPEAT_THRESHOLD,
) -> set[str]:
    """Normalised texts of blocks that look like running headers or footers.

    `pages` is a list of (page_height, blocks) where each block is a PyMuPDF
    block tuple (x0, y0, x1, y1, text, ...). A block qualifies when it lies in
    the top or bottom margin band and its normalised text (digits stripped)
    repeats on at least `repeat_threshold` of all pages.
    """
    counts: Counter[str] = Counter()
    page_count = max(len(pages), 1)
    for page_height, blocks in pages:
        for block in blocks:
            # Normalise the SAME text the filter will test: the filter drops
            # on repair_arabic_text(block[4]), so a header containing a
            # reversed lam-alef must be counted in its repaired form too, or
            # its own repair would make it evade detection.
            text = repair_arabic_text(block[4].strip()) if len(block) > 4 else ""
            if not text:
                continue
            if not _in_margin_band(block, page_height):
                continue
            counts[_normalise_margin_text(text)] += 1

    required = max(2, round(repeat_threshold * page_count))
    return {norm for norm, count in counts.items() if norm and count >= required}


class PdfParser(DocumentParser):
    def supports(self, file_path: str) -> bool:
        return os.path.splitext(file_path)[1].lower() == ".pdf"

    def parse(self, file_path: str, max_pages: int | None = None) -> DocumentAST:
        """Parse a PDF. `max_pages` caps the page count; used by tests and
        probing so a 496-page book does not need a full parse every run."""
        doc = fitz.open(file_path)
        ast = DocumentAST(
            title=os.path.basename(file_path),
            metadata={"source": "pdf", "page_count": doc.page_count},
        )
        current_chapter = Chapter(title=None, index=0)

        # Document-level pass (B1): collect per-page blocks and their dominant
        # font sizes, decide which margin blocks are running headers/footers,
        # and compute the per-page median font size for heading detection (B3).
        pages = []
        for page_idx, page in enumerate(doc):
            if max_pages is not None and page_idx >= max_pages:
                break
            blocks = page.get_text("blocks")
            # One dict extraction per page, then match spans to block bboxes:
            # a per-block clip would re-parse the page once per block.
            detail = page.get_text("dict")
            spans = [
                (fitz.Rect(span["bbox"]), span["size"])
                for b in detail.get("blocks", [])
                if b.get("type", 0) == 0
                for line in b.get("lines", [])
                for span in line.get("spans", [])
            ]
            font_sizes = []
            for block in blocks:
                if len(block) <= 4 or not block[4].strip():
                    font_sizes.append(None)
                    continue
                rect = fitz.Rect(block[0], block[1], block[2], block[3])
                sizes = [size for srect, size in spans if rect.intersects(srect)]
                # Median, not max: one oversized span (a drop cap, a stray
                # Latin word) must not make a body block read as a heading.
                font_sizes.append(statistics.median(sizes) if sizes else None)
            pages.append((page.rect.height, blocks, font_sizes))

        repeated = repeated_margin_blocks(
            [(height, blocks) for height, blocks, _ in pages]
        )

        for page_idx, (page_height, blocks, font_sizes) in enumerate(pages):
            body_sizes = [s for s in font_sizes if s]
            median_font = statistics.median(body_sizes) if body_sizes else None

            for block, font_size in zip(blocks, font_sizes):
                text = unwrap_hard_breaks(repair_arabic_text(block[4].strip()))
                if not text:
                    continue
                # B1: drop a repeated margin block only when THIS occurrence
                # also sits in the band - a body-block match (however unlikely
                # the normalised text) must never be removed for repeating.
                if (
                    _normalise_margin_text(text) in repeated
                    and _in_margin_band(block, page_height)
                ):
                    continue

                is_heading = self._is_likely_heading(
                    text,
                    block,
                    font_size=font_size,
                    median_font_size=median_font,
                )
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
            ast.chapters.append(Chapter(title=None, index=0))

        doc.close()
        return ast

    def _is_likely_heading(
        self,
        text: str,
        block: tuple,
        font_size: float | None = None,
        median_font_size: float | None = None,
    ) -> bool:
        """Heuristic for detecting headings in PDF blocks.

        The old test `text.isupper()` never fires for scripts without case -
        a 496-page Arabic book yielded 21 'chapters', most of them Latin
        bibliography lines. Signals that survive scriptlessness:
        - font size well above the page median (PyMuPDF exposes span sizes),
        - short line length,
        - for cased scripts, all-caps still counts as one signal.
        """
        if len(text) > 120:
            return False
        if text.isupper() and len(text) < 60:
            return True
        if text.endswith(":") and len(text) < 60:
            return True
        if (
            font_size
            and median_font_size
            and font_size >= median_font_size * _HEADING_FONT_RATIO
            and len(text) <= 80
        ):
            return True
        return False
