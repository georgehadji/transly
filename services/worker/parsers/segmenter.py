"""Text segmentation into translation units."""

import re


class Segmenter:
    """Split text into sentences. Basic version tuned for Greek and English."""

    # Greek sentence endings: . ; ! ? followed by space or end
    # Keep abbreviations simple for MVP
    #
    # CJK terminals need their own alternative rather than joining the class
    # above. Chinese does not put a space after 。 so the `\s+|$` requirement
    # never fires, and a whole Chinese paragraph came back as one segment -
    # 291 paragraphs produced 264 segments, essentially no splitting at all.
    # Splitting on the zero-width position straight after the terminal is what
    # gives Chinese the same sentence granularity every other language gets.
    SENTENCE_ENDINGS = re.compile(r"(?<=[.!?;])(?:\s+|$)|(?<=[。！？；])\s*")

    def split(self, text: str) -> list[str]:
        """Split text into sentences, preserving whitespace trimming."""
        if not text:
            return []
        parts = self.SENTENCE_ENDINGS.split(text)
        return [part.strip() for part in parts if part.strip()]

    def split_paragraph(self, paragraph: str, max_length: int = 1000) -> list[str]:
        """Split a paragraph into segments, respecting max length."""
        sentences = self.split(paragraph)
        segments = []
        current = []
        current_len = 0

        for sentence in sentences:
            if current_len + len(sentence) > max_length and current:
                segments.append(" ".join(current))
                current = [sentence]
                current_len = len(sentence)
            else:
                current.append(sentence)
                current_len += len(sentence) + 1

        if current:
            segments.append(" ".join(current))

        return segments if segments else [paragraph]
