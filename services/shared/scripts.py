"""Unicode script detection shared by routing and QA.

`SegmentClassifier._script_matches_language` used to own this logic, but QA's
ConsistencyAgent needs the same decision to spot untranslated output: a
translation that is still in the source script is not a translation. It lives
here because `services/shared` is the only module both api and worker may
import freely, so routing and QA cannot drift into two copies of the ranges.
"""

import unicodedata
from collections import Counter

# Script blocks that identify a Transly-supported language. Latin is shared by
# several languages (en, sv, ...) so it maps to a representative code and
# callers treat it as "some Latin-script language".
_ARABIC_RANGES = (
    ("\u0600", "\u06FF"),
    ("\u0750", "\u077F"),
    ("\u08A0", "\u08FF"),
    ("\uFB50", "\uFDFF"),
    ("\uFE70", "\uFEFF"),
)
_GREEK_RANGES = (
    ("\u0370", "\u03FF"),  # Greek and Coptic
    ("\u1F00", "\u1FFF"),  # Greek extended (polytonic)
)
_HANGUL_RANGES = (
    ("\uAC00", "\uD7AF"),  # Hangul syllables
    ("\u1100", "\u11FF"),  # Hangul jamo
    ("\u3130", "\u318F"),  # Hangul compatibility jamo
)
# Han ideographs. Deliberately excludes the CJK punctuation block (U+3000-303F):
# those are marks, not letters, and counting them would let a Greek sentence
# ending in a full-width period read as partly Chinese.
_HAN_RANGES = (
    ("\u3400", "\u4DBF"),  # CJK unified ideographs extension A
    ("\u4E00", "\u9FFF"),  # CJK unified ideographs
    ("\uF900", "\uFAFF"),  # CJK compatibility ideographs
)

LATIN_SCRIPT_LANGUAGE = "en"


def _in_ranges(char: str, ranges: tuple[tuple[str, str], ...]) -> bool:
    return any(start <= char <= end for start, end in ranges)


def script_matches_language(text: str, language: str) -> bool:
    """Return True when `text` contains characters expected for `language`.

    This prevents routing empty, mis-encoded, or mismatched segments to DeepL.
    For languages that share a script (e.g., Latin) we accept any Latin text;
    for Arabic we require at least one Arabic-script character; for Greek any
    Greek or polytonic-range character; for Korean any Hangul block.
    """
    if not text or not text.strip():
        return False

    stripped = text.strip()
    lang = (language or "").lower().strip()

    if lang == "ar":
        return any(_in_ranges(char, _ARABIC_RANGES) for char in stripped)

    if lang in {"el", "grc"}:
        return any(_in_ranges(char, _GREEK_RANGES) for char in stripped)

    if lang == "ko":
        return any(_in_ranges(char, _HANGUL_RANGES) for char in stripped)

    if lang == "zh":
        return any(_in_ranges(char, _HAN_RANGES) for char in stripped)

    # Latin-script languages (en, sv, and anything unlisted): require at least
    # one letter-like character.
    return any(unicodedata.category(char).startswith("L") for char in stripped)


def has_letters(text: str) -> bool:
    """True when `text` contains at least one letter in any script.

    A segment without letters carries no language: page numbers, rule lines,
    lone punctuation. Translating one costs three LLM calls and ~400 tokens of
    prompt boilerplate to hand back the digits it was given, and the QA judges
    then flag the result because a bare "2" has no counterpart to check.
    """
    return any(unicodedata.category(char).startswith("L") for char in text)


def script_letter_counts(text: str) -> Counter[str]:
    """Count letters of each Transly-supported script in `text`.

    Latin letters are counted under LATIN_SCRIPT_LANGUAGE ("en") since the
    script does not identify a specific language.
    """
    counts: Counter[str] = Counter()
    for char in text:
        if _in_ranges(char, _ARABIC_RANGES):
            counts["ar"] += 1
        elif _in_ranges(char, _GREEK_RANGES):
            counts["el"] += 1
        elif _in_ranges(char, _HANGUL_RANGES):
            counts["ko"] += 1
        elif _in_ranges(char, _HAN_RANGES):
            # Hangul is tested first on purpose. Korean mixes in Hanja, which
            # are Han characters, so a ko segment can legitimately contribute a
            # few "zh" counts; the Hangul majority still wins the dominant vote.
            counts["zh"] += 1
        elif unicodedata.category(char).startswith("L"):
            counts[LATIN_SCRIPT_LANGUAGE] += 1
    return counts


def dominant_script_language(text: str) -> str | None:
    """Return the supported language code whose script dominates `text`.

    Returns None when the text has no letters at all, e.g. pure numbers or
    punctuation, which carry no script signal either way.
    """
    counts = script_letter_counts(text)
    if not counts:
        return None
    return counts.most_common(1)[0][0]
