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

# A3: below this pgvector cosine distance, a segment has a close approved TM
# match and is routed to the cheap tier regardless of the complexity heuristic
# - the few-shot example carries the difficulty. Start at 0.10, tune per pair.
TM_ROUTE_DOWN_THRESHOLD = 0.10

# ISO-639-1 code -> label in the UI, in display order. This table defines which
# languages exist. After editing it or RTL_LANGUAGES, regenerate the TypeScript
# copy: python -m services.shared.generate_language_ts
#
# "zh" means Simplified Chinese throughout Transly. DeepL distinguishes
# ZH-HANS from ZH-HANT and the two are not interchangeable in output, so if
# Traditional is ever needed it must be a separate code ("zh-Hant"), never a
# per-project toggle on this one.
LANGUAGE_LABELS: dict[str, str] = {
    "el": "Greek (Ελληνικά)",
    "en": "English",
    "sv": "Swedish (Svenska)",
    "ar": "Arabic (العربية)",
    "ko": "Korean (한국어)",
    "zh": "Simplified Chinese (简体中文)",
    "ro": "Romanian (Română)",
    "fr": "French (Français)",
    "mi": "Māori (Te Reo Māori)",
    "es": "Spanish (Español)",
    # Added from the Hy-MT2 (Tencent) 33-language coverage list, routed
    # through OpenRouter rather than DeepL - see DEEPL_SUPPORTED below.
    "ja": "Japanese (日本語)",
    "de": "German (Deutsch)",
    "it": "Italian (Italiano)",
    "pt": "Portuguese (Português)",
    "ru": "Russian (Русский)",
    "tr": "Turkish (Türkçe)",
    "th": "Thai (ไทย)",
    "vi": "Vietnamese (Tiếng Việt)",
    "hi": "Hindi (हिन्दी)",
    "pl": "Polish (Polski)",
    "cs": "Czech (Čeština)",
    "nl": "Dutch (Nederlands)",
    "uk": "Ukrainian (Українська)",
    "he": "Hebrew (עברית)",
    "fa": "Persian (فارسی)",
    "ur": "Urdu (اردو)",
}

SUPPORTED_LANGUAGES: set[str] = set(LANGUAGE_LABELS)

# Languages DeepL can translate between in Transly. Verified against DeepL's
# /languages endpoint rather than assumed: it accepts ZH, KO, RO and FR as
# source, and ZH / ZH-HANS / ZH-HANT / KO / RO / FR / FR-CA / FR-FR as target.
# ES is one of DeepL's founding languages and is listed in both directions;
# unlike the codes above it was not re-checked live here, since the account
# was over quota (456) when Spanish was added.
#
# The 16 languages added below from Hy-MT2's coverage list (ja, de, it, pt,
# ru, tr, th, vi, hi, pl, cs, nl, uk, he, fa, ur) are deliberately absent
# here even though DeepL supports most of them: none were verified live
# against the /languages endpoint the way the codes above were, so they
# route through OpenRouter only until someone checks and adds the mapping
# in services/worker/router/clients/deepl.py.
DEEPL_SUPPORTED: set[str] = {"el", "en", "sv", "ar", "ko", "zh", "ro", "fr", "mi", "es"}

# Languages written right-to-left in the editor UI.
RTL_LANGUAGES: set[str] = {"ar", "he", "fa", "ur"}
