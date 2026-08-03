"""Shared language and routing constants."""

# Segments translated concurrently by one worker task.
#
# Each segment makes roughly five network round trips (embedding, rerank,
# provider translate, then two QA judges), so throughput is bound by latency
# rather than CPU. At 3 the full Paisios book projected to 56 hours.
#
# Ceiling is the sync database pool in services/api/database.py, which allows
# pool_size 5 plus max_overflow 10; every worker thread takes its own session,
# so this must stay below 15.
MAX_TRANSLATION_WORKERS = 12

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
