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
    ("\u0600", "\u06ff"),
    ("\u0750", "\u077f"),
    ("\u08a0", "\u08ff"),
    ("\ufb50", "\ufdff"),
    ("\ufe70", "\ufeff"),
)
_GREEK_RANGES = (
    ("\u0370", "\u03ff"),  # Greek and Coptic
    ("\u1f00", "\u1fff"),  # Greek extended (polytonic)
)
_HANGUL_RANGES = (
    ("\uac00", "\ud7af"),  # Hangul syllables
    ("\u1100", "\u11ff"),  # Hangul jamo
    ("\u3130", "\u318f"),  # Hangul compatibility jamo
)
# Han ideographs. Deliberately excludes the CJK punctuation block (U+3000-303F):
# those are marks, not letters, and counting them would let a Greek sentence
# ending in a full-width period read as partly Chinese.
_HAN_RANGES = (
    ("\u3400", "\u4dbf"),  # CJK unified ideographs extension A
    ("\u4e00", "\u9fff"),  # CJK unified ideographs
    ("\uf900", "\ufaff"),  # CJK compatibility ideographs
)
_KANA_RANGES = (
    ("\u3040", "\u309f"),  # Hiragana
    ("\u30a0", "\u30ff"),  # Katakana
)
_CYRILLIC_RANGES = (
    ("\u0400", "\u04ff"),  # Cyrillic
    ("\u0500", "\u052f"),  # Cyrillic Supplement
)
_DEVANAGARI_RANGES = (("\u0900", "\u097f"),)
_THAI_RANGES = (("\u0e00", "\u0e7f"),)
_HEBREW_RANGES = (("\u0590", "\u05ff"),)

LATIN_SCRIPT_LANGUAGE = "en"
# Cyrillic is shared by ru and uk the same way Latin is shared by en/sv/etc.,
# so both resolve to a single representative code.
CYRILLIC_SCRIPT_LANGUAGE = "ru"


def _in_ranges(char: str, ranges: tuple[tuple[str, str], ...]) -> bool:
    return any(start <= char <= end for start, end in ranges)


def script_matches_language(text: str, language: str) -> bool:
    """Return True when `text` contains characters expected for `language`.

    This prevents routing empty, mis-encoded, or mismatched segments to DeepL.
    For languages that share a script (e.g., Latin, or Arabic/Persian/Urdu) we
    accept any character from that script; for Greek any Greek or
    polytonic-range character; for Korean any Hangul block; for Japanese any
    Hiragana/Katakana block (Kanji alone is not required, since Japanese text
    reliably mixes in kana).
    """
    if not text or not text.strip():
        return False

    stripped = text.strip()
    lang = (language or "").lower().strip()

    # Arabic, Persian and Urdu all use the Arabic script block, the same way
    # several languages below share Latin or Cyrillic.
    if lang in {"ar", "fa", "ur"}:
        return any(_in_ranges(char, _ARABIC_RANGES) for char in stripped)

    if lang in {"el", "grc"}:
        return any(_in_ranges(char, _GREEK_RANGES) for char in stripped)

    if lang == "ko":
        return any(_in_ranges(char, _HANGUL_RANGES) for char in stripped)

    if lang == "zh":
        return any(_in_ranges(char, _HAN_RANGES) for char in stripped)

    if lang == "ja":
        return any(_in_ranges(char, _KANA_RANGES) for char in stripped)

    if lang in {"ru", "uk"}:
        return any(_in_ranges(char, _CYRILLIC_RANGES) for char in stripped)

    if lang == "hi":
        return any(_in_ranges(char, _DEVANAGARI_RANGES) for char in stripped)

    if lang == "th":
        return any(_in_ranges(char, _THAI_RANGES) for char in stripped)

    if lang == "he":
        return any(_in_ranges(char, _HEBREW_RANGES) for char in stripped)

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

    Latin letters are counted under LATIN_SCRIPT_LANGUAGE ("en"), and
    Cyrillic under CYRILLIC_SCRIPT_LANGUAGE ("ru"), since neither script
    identifies a single specific language. Arabic-script letters (Arabic,
    Persian, Urdu) are likewise counted under "ar" as the representative code.
    """
    counts: Counter[str] = Counter()
    for char in text:
        if _in_ranges(char, _ARABIC_RANGES):
            counts["ar"] += 1
        elif _in_ranges(char, _GREEK_RANGES):
            counts["el"] += 1
        elif _in_ranges(char, _HANGUL_RANGES):
            counts["ko"] += 1
        elif _in_ranges(char, _KANA_RANGES):
            # Kana is tested before Han for the same reason Hangul is: a
            # Japanese segment mixes in Kanji, which are Han characters, so it
            # can legitimately contribute some "zh" counts too. The kana
            # majority still wins the dominant vote.
            counts["ja"] += 1
        elif _in_ranges(char, _HAN_RANGES):
            # Hangul and Kana are tested first on purpose. Korean mixes in
            # Hanja and Japanese mixes in Kanji, both Han characters, so a ko
            # or ja segment can legitimately contribute a few "zh" counts; the
            # Hangul/kana majority still wins the dominant vote.
            counts["zh"] += 1
        elif _in_ranges(char, _CYRILLIC_RANGES):
            counts[CYRILLIC_SCRIPT_LANGUAGE] += 1
        elif _in_ranges(char, _DEVANAGARI_RANGES):
            counts["hi"] += 1
        elif _in_ranges(char, _THAI_RANGES):
            counts["th"] += 1
        elif _in_ranges(char, _HEBREW_RANGES):
            counts["he"] += 1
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
