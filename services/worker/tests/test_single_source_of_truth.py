"""Guards the single-source-of-truth rule for model ids, endpoints and keys.

Model ids and provider URLs churn. When the same string is written in several
files, a deprecation becomes several silent breakages instead of one edit, and
that is exactly how google/gemini-1.5-flash-latest survived in the fallback
chain after OpenRouter stopped serving it. These tests fail if a literal
creeps back in outside services/shared/models.py.
"""

import re
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[2]
SOURCE_OF_TRUTH = SERVICES / "shared" / "models.py"

# Vendor-prefixed model ids, e.g. "openai/gpt-4o" or "cohere/rerank-4-fast". Any
# vendor counts, because a list of them goes stale; only MIME types are exempt.
MODEL_ID = re.compile(
    r"""["'](?!(?:application|audio|font|image|multipart|text|video)/)"""
    r"""[a-z0-9-]+/[a-zA-Z0-9._:-]+["']"""
)
PROVIDER_URL = re.compile(r"""["']https://(?:openrouter\.ai|[a-z-]*\.?deepl\.com)[^"']*["']""")
# os.getenv("...KEY"), which should come from Settings instead.
RAW_KEY_READ = re.compile(r"""os\.(?:getenv|environ)\w*\(\s*["'][A-Z_]*(?:KEY|SECRET|TOKEN)["']""")


def _python_sources() -> list[Path]:
    return [
        p
        for p in SERVICES.rglob("*.py")
        if "tests" not in p.parts and "alembic" not in p.parts and p != SOURCE_OF_TRUTH
    ]


def _offenders(pattern: re.Pattern) -> list[str]:
    found = []
    for path in _python_sources():
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for match in pattern.findall(line):
                found.append(f"{path.relative_to(SERVICES)}:{i}: {match}")
    return found


def test_source_of_truth_module_exists():
    assert SOURCE_OF_TRUTH.is_file()


def test_scanner_recognises_every_registered_model_id():
    from services.shared import models

    registered = {*models.MODEL_PRICING, *models.RERANK_MODELS, models.EMBEDDING_MODEL}
    missed = [model for model in registered if not MODEL_ID.fullmatch(f'"{model}"')]
    assert not missed
    assert not MODEL_ID.search('"application/pdf"')


def test_embedding_model_matches_the_stored_vectors():
    """Changing either half needs a migration and a re-embed of every TM row.

    Another 1536-dimension model would raise no error at all: it would mix two
    vector spaces in one table and quietly ruin every search.
    """
    from services.shared.models import EMBEDDING_MODEL
    from services.shared.models_db import TranslationMemoryEntry

    dimensions = TranslationMemoryEntry.__table__.c.embedding.type.dim
    assert (EMBEDDING_MODEL, dimensions) == ("openai/text-embedding-3-small", 1536)


def test_no_model_ids_outside_the_source_of_truth():
    offenders = _offenders(MODEL_ID)
    assert (
        not offenders
    ), "Model ids must be defined in services/shared/models.py and imported:\n  " + "\n  ".join(
        offenders
    )


def test_no_raw_credential_reads():
    # Keys come from services.api.config.Settings, which validates them at
    # startup. Reading os.environ directly bypasses that and spreads the
    # variable name across the codebase.
    offenders = _offenders(RAW_KEY_READ)
    assert not offenders, (
        "Read credentials from services.api.config.settings, not the environment:\n  "
        + "\n  ".join(offenders)
    )


def test_no_provider_urls_outside_the_source_of_truth():
    offenders = _offenders(PROVIDER_URL)
    assert (
        not offenders
    ), "Provider endpoints must be defined in services/shared/models.py:\n  " + "\n  ".join(
        offenders
    )


@pytest.mark.parametrize("name", ["MODEL_PRICING", "TRANSLATION_FALLBACK_MODELS", "RERANK_MODELS"])
def test_every_referenced_model_has_a_home(name):
    from services.shared import models

    assert getattr(models, name), f"{name} must not be empty"


def test_fallback_models_are_priced():
    from services.shared import models

    unpriced = [m for m in models.TRANSLATION_FALLBACK_MODELS if m not in models.MODEL_PRICING]
    assert not unpriced, f"Fallback models missing from MODEL_PRICING: {unpriced}"


def test_selected_models_are_priced():
    from services.shared import models

    for name in (
        "TRANSLATION_MODEL_CHEAP",
        "TRANSLATION_MODEL_STRONG",
        "QA_JUDGE_MODEL",
    ):
        model = getattr(models, name)
        assert model in models.MODEL_PRICING, f"{name} ({model}) missing from MODEL_PRICING"


def test_routed_model_tiers_are_priced():
    """A1: every model named in MODEL_ROUTES must appear in MODEL_PRICING,
    the same load-bearing check the fallback chain already has."""
    from services.shared import models

    for pair, tier in models.MODEL_ROUTES.items():
        for model in (tier.cheap, tier.strong):
            assert (
                model in models.MODEL_PRICING
            ), f"{pair} tier model {model} missing from MODEL_PRICING"


def test_default_tier_matches_the_global_constants():
    from services.shared import models

    assert models.DEFAULT_TIER == models.ModelTier(
        cheap=models.TRANSLATION_MODEL_CHEAP,
        strong=models.TRANSLATION_MODEL_STRONG,
    )


def test_supported_languages_match_the_ts_list():
    """Adding a language means touching Python and TS in lockstep - CLAUDE.md
    calls this out explicitly, because a code present in only one of them
    yields a project the UI offers and the backend rejects (or vice versa)."""
    from services.shared.constants import LANGUAGE_LABELS, SUPPORTED_LANGUAGES

    ts_path = SERVICES.parents[0] / "packages" / "shared" / "src" / "types" / "project.ts"
    ts_source = ts_path.read_text(encoding="utf-8")

    match = re.search(r"SUPPORTED_LANGUAGES = \[(.*?)\] as const", ts_source, re.DOTALL)
    assert match, "SUPPORTED_LANGUAGES not found in project.ts"
    ts_languages = set(re.findall(r'"(\w+)"', match.group(1)))

    assert SUPPORTED_LANGUAGES == ts_languages, (
        f"SUPPORTED_LANGUAGES (Python) vs project.ts disagree: "
        f"python-only={SUPPORTED_LANGUAGES - ts_languages}, "
        f"ts-only={ts_languages - SUPPORTED_LANGUAGES}"
    )
    # A supported language with no label renders as a blank option.
    assert (
        set(LANGUAGE_LABELS) == SUPPORTED_LANGUAGES
    ), f"LANGUAGE_LABELS missing: {SUPPORTED_LANGUAGES - set(LANGUAGE_LABELS)}"


def test_segment_status_enum_matches_the_ts_schema():
    """A status value added to one side and not the other is exactly how the
    'failed' status shipped in schemas.py before this test existed - correct
    in the DB, absent from the enum meant to describe it."""
    from services.shared.schemas import SegmentStatus

    ts_path = SERVICES.parents[0] / "packages" / "shared" / "src" / "types" / "project.ts"
    ts_source = ts_path.read_text(encoding="utf-8")
    match = re.search(r"segmentStatusSchema = z\.enum\(\[(.*?)\]\)", ts_source, re.DOTALL)
    assert match, "segmentStatusSchema not found in project.ts"
    ts_values = set(re.findall(r'"(\w+)"', match.group(1)))

    py_values = {member.value for member in SegmentStatus}
    assert py_values == ts_values, (
        f"SegmentStatus (Python) vs segmentStatusSchema (TS) disagree: "
        f"python-only={py_values - ts_values}, ts-only={ts_values - py_values}"
    )
