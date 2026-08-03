"""Segment router: decides which translation engine/model to use per segment.

The classifier keeps domain logic independent of provider details. It uses
lightweight heuristics (language support, script detection, length, formatting)
to choose between DeepL and an OpenRouter LLM.
"""

import unicodedata
from dataclasses import dataclass

from services.shared.constants import DEEPL_SUPPORTED
from services.shared.models import TRANSLATION_MODEL_CHEAP, TRANSLATION_MODEL_STRONG

# Heuristic: segments below this length are candidates for DeepL.
_DEEPL_MAX_LENGTH = 1000

# Model ids live in services.shared.models; see the note there on why.
_DEFAULT_CHEAP_MODEL = TRANSLATION_MODEL_CHEAP
_DEFAULT_STRONG_MODEL = TRANSLATION_MODEL_STRONG


@dataclass(frozen=True)
class TranslationStrategy:
    provider: str
    model: str


class SegmentClassifier:
    """Pick a translation strategy for a single segment.

    Rules (applied in order):
    1. If DeepL supports both directions and the segment looks "simple", use DeepL.
    2. Otherwise fall back to an OpenRouter model chosen by complexity.
    """

    def classify(
        self,
        text: str,
        source_lang: str,
        target_lang: str,
    ) -> TranslationStrategy:
        source_lang = source_lang.lower().strip()
        target_lang = target_lang.lower().strip()

        if self._should_use_deepl(text, source_lang, target_lang):
            return TranslationStrategy(provider="deepl", model="deepl")

        if self._is_complex(text):
            return TranslationStrategy(provider="openrouter", model=_DEFAULT_STRONG_MODEL)

        return TranslationStrategy(provider="openrouter", model=_DEFAULT_CHEAP_MODEL)

    def _should_use_deepl(self, text: str, source_lang: str, target_lang: str) -> bool:
        if source_lang not in DEEPL_SUPPORTED or target_lang not in DEEPL_SUPPORTED:
            return False
        if not self._script_matches_language(text, source_lang):
            return False
        if self._is_complex(text):
            return False
        return True

    @staticmethod
    def _is_complex(text: str) -> bool:
        """Return True when a segment likely needs an LLM instead of DeepL."""
        if len(text) > _DEEPL_MAX_LENGTH:
            return True
        # Poetry / dialogue / nested formatting hints increase complexity.
        if text.count("\n") > 3:
            return True
        # Heavy numeric/tabular content.
        if text.count("|") >= 4 or text.count("\t") >= 4:
            return True
        return False

    @staticmethod
    def _script_matches_language(text: str, language: str) -> bool:
        """Validate that `text` contains characters expected for `language`.

        This prevents routing empty, mis-encoded, or mismatched segments to
        DeepL. For languages that share a script (e.g., Latin) we accept any
        Latin text; for Arabic we require at least one Arabic script character
        or common punctuation.
        """
        if not text.strip():
            return False

        stripped = text.strip()

        if language == "ar":
            return any(
                "\u0600" <= char <= "\u06FF"
                or "\u0750" <= char <= "\u077F"
                or "\u08A0" <= char <= "\u08FF"
                or "\uFB50" <= char <= "\uFDFF"
                or "\uFE70" <= char <= "\uFEFF"
                for char in stripped
            )

        if language in {"el", "grc"}:
            return any(
                "\u0370" <= char <= "\u03FF"
                or "\u1F00" <= char <= "\u1FFF"
                for char in stripped
            )

        # Latin-script languages: require at least one letter-like character.
        return any(unicodedata.category(char).startswith("L") for char in stripped)

    @staticmethod
    def normalize_language_code(code: str) -> str:
        """Normalize common variants to ISO-639-1 codes used by Transly."""
        code = code.lower().strip()
        aliases = {
            "greek": "el",
            "gr": "el",
            "english": "en",
            "eng": "en",
            "swedish": "sv",
            "swe": "sv",
            "svenska": "sv",
            "arabic": "ar",
            "ara": "ar",
        }
        return aliases.get(code, code)
