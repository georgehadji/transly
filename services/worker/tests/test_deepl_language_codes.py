"""Tests for DeepL language code mapping.

DeepL accepts regional variants (`EN-US`) only as `target_lang`; `source_lang`
must be a generic code (`EN`).
"""

import pytest

from services.shared.constants import DEEPL_SUPPORTED
from services.worker.router.clients.deepl import (
    to_deepl_source_lang,
    to_deepl_target_lang,
)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("el", "EL"),
        ("en", "EN"),
        ("sv", "SV"),
        ("ar", "AR"),
        ("ko", "KO"),
        # Bare ZH as source; DeepL rejects ZH-HANS in source_lang.
        ("zh", "ZH"),
        ("ro", "RO"),
    ],
)
def test_source_lang_uses_generic_codes(code, expected):
    assert to_deepl_source_lang(code) == expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("el", "EL"),
        ("en", "EN-US"),
        ("sv", "SV"),
        ("ar", "AR"),
        ("ko", "KO"),
        # Simplified is named explicitly as target; bare ZH is DeepL's legacy
        # alias for it, and relying on that alias hides the Hans/Hant choice.
        ("zh", "ZH-HANS"),
        ("ro", "RO"),
    ],
)
def test_target_lang_uses_regional_variant_for_english(code, expected):
    assert to_deepl_target_lang(code) == expected


def test_source_lang_never_returns_regional_variant_for_supported_languages():
    for code in DEEPL_SUPPORTED:
        assert "-" not in to_deepl_source_lang(code)


def test_source_lang_strips_regional_suffix_from_unknown_codes():
    assert to_deepl_source_lang("pt-br") == "PT"


def test_target_lang_preserves_regional_suffix_for_unknown_codes():
    assert to_deepl_target_lang("pt-br") == "PT-BR"


def test_mapping_normalizes_case_and_whitespace():
    assert to_deepl_source_lang(" EN ") == "EN"
    assert to_deepl_target_lang(" EN ") == "EN-US"


def test_french_uses_the_generic_code_in_both_directions():
    """DeepL still accepts bare FR as a target, unlike English where plain EN
    is rejected. FR-CA is a separate variant, not a display detail."""
    assert to_deepl_source_lang("fr") == "FR"
    assert to_deepl_target_lang("fr") == "FR"


def test_spanish_uses_the_generic_code_in_both_directions():
    """Plain ES both ways, like FR. ES-419 (Latin American) is a separate
    DeepL target, so it must never be reached by normalizing es-MX onto es."""
    assert to_deepl_source_lang("es") == "ES"
    assert to_deepl_target_lang("es") == "ES"


def test_latin_american_spanish_is_not_folded_onto_european():
    """The fr-CA rule applied to Spanish: a project asking for Latin American
    Spanish must not silently receive Peninsular Spanish."""
    from services.worker.router.classifier import SegmentClassifier

    normalize = SegmentClassifier.normalize_language_code
    assert normalize("es-419") != "es"
    assert normalize("es-mx") != "es"
    # The European tag is safe to fold, since bare ES is what it means.
    assert normalize("es-es") == "es"


def test_maori_uses_the_generic_code_in_both_directions():
    """DeepL lists MI as source and target. The live call could not be
    confirmed - the account was over quota (HTTP 456) when this was written -
    so this guards the mapping, not DeepL's behaviour."""
    assert to_deepl_source_lang("mi") == "MI"
    assert to_deepl_target_lang("mi") == "MI"


def test_quota_exhaustion_fails_fast_without_retrying():
    """456 means the month's characters are gone. Retrying it burns the full
    1+2+4s backoff per segment before the gateway falls through to
    OpenRouter - hours of sleeping across a book."""
    import httpx
    import pytest as _pytest

    from services.worker.router.clients.deepl import DeepLClient, DeepLQuotaExceeded

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(456, json={"message": "Quota Exceeded"})

    client = DeepLClient(api_key="fake:fx")
    client.client = httpx.Client(transport=httpx.MockTransport(handler))

    with _pytest.raises(DeepLQuotaExceeded):
        client.translate("text", "el", "en")
    assert calls["n"] == 1, "456 must not be retried"


def test_server_errors_are_still_retried():
    """5xx is the case retrying exists for, so it must keep the backoff."""
    import httpx
    import pytest as _pytest

    from services.worker.router.clients.deepl import DeepLClient

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, json={"message": "unavailable"})

    client = DeepLClient(api_key="fake:fx")
    client.client = httpx.Client(transport=httpx.MockTransport(handler))

    with _pytest.raises(Exception):
        client.translate("text", "el", "en", max_retries=1)
    assert calls["n"] == 2, "5xx must still retry"


def test_bad_key_fails_fast():
    import httpx
    import pytest as _pytest

    from services.worker.router.clients.deepl import DeepLClient

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(403, json={"message": "forbidden"})

    client = DeepLClient(api_key="fake:fx")
    client.client = httpx.Client(transport=httpx.MockTransport(handler))

    with _pytest.raises(httpx.HTTPStatusError):
        client.translate("text", "el", "en")
    assert calls["n"] == 1
