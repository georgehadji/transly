"""Segment router: decides which translation engine/model to use per segment.

The classifier keeps domain logic independent of provider details. It uses
lightweight heuristics (language support, script detection, length, formatting)
to choose between DeepL and an OpenRouter LLM.
"""

from dataclasses import dataclass

from services.shared.constants import DEEPL_SUPPORTED, TM_ROUTE_DOWN_THRESHOLD
from services.shared.models import DEFAULT_TIER, tier_for
from services.shared.scripts import script_matches_language

# Heuristic: segments below this length are candidates for DeepL.
_DEEPL_MAX_LENGTH = 1000

# Model ids live in services.shared.models; see the note there on why.
_DEFAULT_CHEAP_MODEL = DEFAULT_TIER.cheap
_DEFAULT_STRONG_MODEL = DEFAULT_TIER.strong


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
        tm_distance: float | None = None,
    ) -> TranslationStrategy:
        """Pick a translation strategy for a single segment.

        `tm_distance` is the closest translation-memory distance for the
        segment, when one exists. Below TM_ROUTE_DOWN_THRESHOLD the few-shot
        example carries the difficulty, so the cheap tier is forced even for
        text the complexity heuristic would otherwise escalate.
        """
        source_lang = source_lang.lower().strip()
        target_lang = target_lang.lower().strip()

        tier = tier_for(source_lang, target_lang)

        if self._should_use_deepl(text, source_lang, target_lang):
            # `model` is the understudy the gateway falls to when DeepL is
            # unavailable, not a DeepL model id - DeepL takes no model
            # argument. It used to be the literal "deepl", which is not an
            # OpenRouter model: with the quota spent, every simple segment
            # fired one guaranteed-400 request and then landed on the head of
            # TRANSLATION_FALLBACK_MODELS, bypassing MODEL_ROUTES for exactly
            # the segments DeepL used to own. DeepL is only chosen for text
            # `_is_complex` rejects, so the cheap tier is the same call this
            # method would have returned anyway.
            return TranslationStrategy(provider="deepl", model=tier.cheap)

        close_tm_match = (
            tm_distance is not None and tm_distance < TM_ROUTE_DOWN_THRESHOLD
        )
        if self._is_complex(text) and not close_tm_match:
            return TranslationStrategy(provider="openrouter", model=tier.strong)

        return TranslationStrategy(provider="openrouter", model=tier.cheap)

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

        Shared implementation in services.shared.scripts so QA's Consistency
        Agent uses the same ranges to detect untranslated output.
        """
        return script_matches_language(text, language)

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
            "korean": "ko",
            "kor": "ko",
            "chinese": "zh",
            "zho": "zh",
            "chi": "zh",
            # Simplified is what "zh" means here, so the common Simplified
            # locale tags normalize onto it. zh-Hant is intentionally absent:
            # silently folding Traditional into Simplified would produce
            # confidently wrong output rather than an error.
            "zh-cn": "zh",
            "zh-hans": "zh",
            "zh-sg": "zh",
            "romanian": "ro",
            "ron": "ro",
            "rum": "ro",
            "french": "fr",
            "fra": "fr",
            "fre": "fr",
            "fr-fr": "fr",
            "maori": "mi",
            "māori": "mi",
            "mri": "mi",
            "mao": "mi",
            "te reo": "mi",
            "te reo maori": "mi",
            "spanish": "es",
            "spa": "es",
            "español": "es",
            "espanol": "es",
            "castellano": "es",
            "es-es": "es",
            "japanese": "ja",
            "jpn": "ja",
            "german": "de",
            "deu": "de",
            "ger": "de",
            "deutsch": "de",
            "italian": "it",
            "ita": "it",
            "italiano": "it",
            "portuguese": "pt",
            "por": "pt",
            "português": "pt",
            "portugues": "pt",
            "pt-pt": "pt",
            "russian": "ru",
            "rus": "ru",
            "русский": "ru",
            "turkish": "tr",
            "tur": "tr",
            "türkçe": "tr",
            "turkce": "tr",
            "thai": "th",
            "tha": "th",
            "ไทย": "th",
            "vietnamese": "vi",
            "vie": "vi",
            "hindi": "hi",
            "hin": "hi",
            "polish": "pl",
            "pol": "pl",
            "polski": "pl",
            "czech": "cs",
            "ces": "cs",
            "cze": "cs",
            "čeština": "cs",
            "cestina": "cs",
            "dutch": "nl",
            "nld": "nl",
            "nederlands": "nl",
            "ukrainian": "uk",
            "ukr": "uk",
            "українська": "uk",
            "hebrew": "he",
            "heb": "he",
            "עברית": "he",
            "persian": "fa",
            "farsi": "fa",
            "per": "fa",
            "fas": "fa",
            "فارسی": "fa",
            "urdu": "ur",
            "urd": "ur",
            "اردو": "ur",
            # pt-BR is deliberately absent, unlike pt-PT above: Brazilian
            # Portuguese is a distinct variant some providers treat as its own
            # target (like fr-CA and es-419 below), so it must not silently
            # resolve to the European default "pt" means here.
            # fr-CA is deliberately absent: Canadian French is a distinct
            # DeepL target and folding it onto fr would silently ship
            # Metropolitan French to a project that asked for Quebec.
            # es-419/es-MX are absent for the same reason: "es" maps to DeepL
            # ES (European), so folding a Latin American tag onto it would
            # ship Peninsular Spanish to a project that asked for Mexican.
        }
        return aliases.get(code, code)
