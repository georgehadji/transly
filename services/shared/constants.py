"""Shared language and routing constants."""

SUPPORTED_LANGUAGES: set[str] = {"el", "en", "sv", "ar"}

# Languages DeepL can translate between in Transly.
DEEPL_SUPPORTED: set[str] = {"el", "en", "sv", "ar"}

# Languages written right-to-left in the editor UI.
RTL_LANGUAGES: set[str] = {"ar"}

LANGUAGE_NAMES: dict[str, str] = {
    "el": "Greek",
    "en": "English",
    "sv": "Swedish",
    "ar": "Arabic",
}

# ISO-639-1 code → human-readable locale label for prompts / UI.
LANGUAGE_LABELS: dict[str, str] = {
    "el": "Greek (Ελληνικά)",
    "en": "English",
    "sv": "Swedish (Svenska)",
    "ar": "Arabic (العربية)",
}
