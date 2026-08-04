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


def test_maori_uses_the_generic_code_in_both_directions():
    """DeepL lists MI as source and target. The live call could not be
    confirmed - the account was over quota (HTTP 456) when this was written -
    so this guards the mapping, not DeepL's behaviour."""
    assert to_deepl_source_lang("mi") == "MI"
    assert to_deepl_target_lang("mi") == "MI"
