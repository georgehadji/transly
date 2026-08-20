"""DeepL API client."""

from dataclasses import dataclass

import httpx

from services.api.config import settings
from services.shared.models import DEEPL_API_URL_FREE, DEEPL_API_URL_PRO

# Aliased for existing callers; the values live in services.shared.models.
DEEPL_API_URL = DEEPL_API_URL_FREE

# ISO-639-1 code → DeepL API language code.
#
# DeepL treats source and target codes differently: `source_lang` accepts only
# generic language codes (`EN`), while `target_lang` accepts regional variants
# (`EN-US`, `EN-GB`). Sending a regional variant as `source_lang` is rejected,
# so the two directions need separate maps.
DEEPL_SOURCE_LANGUAGE_MAP = {
    "el": "EL",
    "en": "EN",
    "sv": "SV",
    "ar": "AR",
    "ko": "KO",
    "zh": "ZH",
    "ro": "RO",
    "fr": "FR",
    "mi": "MI",
    "es": "ES",
}

# Chinese target is ZH-HANS, not the bare ZH the source map uses. DeepL accepts
# both, but bare ZH is its legacy alias for Simplified; naming the script
# explicitly is what keeps this honest if ZH-HANT is ever added alongside.
DEEPL_TARGET_LANGUAGE_MAP = {
    "el": "EL",
    "en": "EN-US",
    "sv": "SV",
    "ar": "AR",
    "ko": "KO",
    "zh": "ZH-HANS",
    "ro": "RO",
    # Plain FR, not FR-FR. DeepL still accepts the generic code for French,
    # unlike English where bare EN is rejected as a target. FR-CA is a
    # genuinely different variant and would need its own language code.
    "fr": "FR",
    # DeepL lists MI in both directions, but the live call could not be
    # verified: the account returned 456 (quota exceeded) on every request
    # while this was measured. Treat DeepL Maori as declared-but-unproven.
    "mi": "MI",
    # Plain ES, like FR: DeepL accepts the generic code as a target. ES-419
    # (Latin American Spanish) is a genuinely different DeepL target and would
    # need its own language code, exactly as FR-CA does - see the alias table
    # in classifier.py for why es-MX and friends are not folded onto this.
    "es": "ES",
}


def to_deepl_source_lang(code: str) -> str:
    """Map an ISO-639-1 code to a DeepL `source_lang` value."""
    normalized = code.lower().strip()
    if normalized in DEEPL_SOURCE_LANGUAGE_MAP:
        return DEEPL_SOURCE_LANGUAGE_MAP[normalized]
    # Unknown code: strip any regional suffix, since source_lang rejects them.
    return normalized.split("-")[0].upper()


def to_deepl_target_lang(code: str) -> str:
    """Map an ISO-639-1 code to a DeepL `target_lang` value."""
    normalized = code.lower().strip()
    if normalized in DEEPL_TARGET_LANGUAGE_MAP:
        return DEEPL_TARGET_LANGUAGE_MAP[normalized]
    return normalized.upper()


# DeepL statuses that will not change by asking again. Retrying these burns the
# full 1+2+4s backoff per segment before the gateway falls through to
# OpenRouter - on a book with 1897 DeepL-routable segments that is hours of
# pure sleeping, which is what an exhausted quota actually produced.
#
#   456 quota exceeded     403 bad key     401 unauthorised
#   400 malformed request  404 unknown endpoint
#
# 429 (rate limit) and 5xx are deliberately absent: those do clear on their
# own, so they keep the retry.
_NON_RETRYABLE_STATUS = frozenset({400, 401, 403, 404, 456})


class DeepLQuotaExceeded(RuntimeError):
    """Raised on 456 so callers can tell 'out of quota' from 'broken'."""


@dataclass
class DeepLResponse:
    text: str
    detected_source_language: str | None


class DeepLClient:
    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or settings.deepl_api_key
        if not self.api_key:
            raise ValueError("DEEPL_API_KEY is not set")
        self.base_url = (
            DEEPL_API_URL_PRO if ":fx" not in self.api_key else DEEPL_API_URL
        )
        self.client = httpx.Client(timeout=60.0)

    def translate(
        self,
        text: str,
        source_lang: str,
        target_lang: str,
        max_retries: int = 3,
    ) -> DeepLResponse:
        last_error = None

        for attempt in range(max_retries + 1):
            try:
                response = self.client.post(
                    self.base_url,
                    headers={"Authorization": f"DeepL-Auth-Key {self.api_key}"},
                    data={
                        "text": text,
                        "source_lang": to_deepl_source_lang(source_lang),
                        "target_lang": to_deepl_target_lang(target_lang),
                    },
                )
                response.raise_for_status()
                data = response.json()
                translation = data["translations"][0]
                return DeepLResponse(
                    text=translation["text"],
                    detected_source_language=translation.get(
                        "detected_source_language"
                    ),
                )
            except httpx.HTTPStatusError as e:
                status = e.response.status_code
                if status in _NON_RETRYABLE_STATUS:
                    if status == 456:
                        raise DeepLQuotaExceeded(
                            "DeepL character quota exhausted; falling back to "
                            "the OpenRouter chain"
                        ) from e
                    raise
                last_error = e
                if attempt < max_retries:
                    import time

                    time.sleep(2**attempt)
                continue
            except Exception as e:
                last_error = e
                if attempt < max_retries:
                    import time

                    time.sleep(2**attempt)
                continue

        raise last_error or RuntimeError("DeepL request failed")
