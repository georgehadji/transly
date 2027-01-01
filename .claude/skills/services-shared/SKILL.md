---
name: services-shared
description: Map of services/shared — the Python shared kernel (LLM model registry, ORM models, DB engines, language constants, Pydantic schemas, script detection). Use when changing model ids/pricing/routes, language lists, segment statuses, DB models, or Unicode script rules.
---

# services/shared — Python shared kernel

The only package both `services/api` and `services/worker` may import freely. No barrel — consumers import submodules directly. It imports nothing from either (test-enforced). Importing `db.py` or `models_db.py` constructs `Settings`, so `SECRET_KEY` must be valid even in worker-only/test contexts; the other modules do not need it.

## Files

| File | Purpose |
|---|---|
| `models.py` | **LLM model registry — single source of truth** for model ids, provider URLs, pricing. `TRANSLATION_MODEL_CHEAP`/`STRONG` (qwen3.7-plus/max), `ModelTier` + `DEFAULT_TIER`, per-pair `MODEL_ROUTES` + `tier_for()`, `TRANSLATION_FALLBACK_MODELS` (one vendor each so one outage can't exhaust the chain), `QA_JUDGE_MODEL`, `EMBEDDING_MODEL`, `RERANK_MODELS`, `MODEL_PRICING` (USD/1M tokens), `DEEPL_MILLI_CENTS_PER_CHAR`. Comments are load-bearing eval history — don't strip them. |
| `models_db.py` | **SQLAlchemy ORM models** (unrelated to models.py despite the name): `User`, `Project`, `Document`, `Chapter`, `Segment`, `GlossaryEntry`, `TranslationMemoryEntry`, `SegmentFeedback`. |
| `db.py` | Async engine/session (API, pool 10+20) and sync engine/session (workers/Alembic, pool 5+10), `Base`, `get_db()`. |
| `constants.py` | `MAX_TRANSLATION_WORKERS = 12`, `TM_ROUTE_DOWN_THRESHOLD = 0.10`, `LANGUAGE_LABELS` (defines the 26 languages and their order in the UI), `SUPPORTED_LANGUAGES` (derived from it), `DEEPL_SUPPORTED` (10), `RTL_LANGUAGES` (read only by the generator). |
| `config.py` | `Settings` (pydantic-settings, reads repo-root `.env` via absolute path) — single source of DB/Valkey/Celery URLs, secrets, provider keys, `escalation_enabled`, `reasoning_enabled`, `admin_api_key`. **Rejects placeholder/short (<32 char) `SECRET_KEY` at import time** — app, worker, and Alembic all fail fast without a real key. Unknown `.env` keys are ignored, because `.env` also holds `POSTGRES_*` for the prod compose file; a misspelt setting therefore falls back to its default silently. Tests must pass `_env_file=None`. |
| `generate_language_ts.py` | Writes the TypeScript copy of the language constants. |
| `schemas.py` | Shared Pydantic v2: `ProjectStatus`, `DocumentStatus`, `SegmentStatus` enums; `ProjectCreate/Response` (language validators live here → the API's 422s), glossary schemas. |
| `scripts.py` | Unicode script detection shared by routing (classifier) and QA (ConsistencyAgent): `script_matches_language`, `has_letters`, `script_letter_counts`, `dominant_script_language`. Ranges for Arabic, Greek (incl. polytonic), Hangul, Han, Kana, Cyrillic, Devanagari, Thai, Hebrew. |

## Test-enforced invariants (`services/worker/tests/test_single_source_of_truth.py`)

- No vendor-prefixed model id or provider URL literal anywhere in `services/` outside `models.py` (regex scan; comment lines skipped). Any quoted `word/word` string counts, whatever the vendor; only MIME types are exempt.
- `EMBEDDING_MODEL` and the `Vector(1536)` column are pinned as a pair. Changing the model needs a migration and a re-embed of every TM row, even at the same dimension.
- Every model in fallback chain / tier constants / `QA_JUDGE_MODEL` / `MODEL_ROUTES` must be in `MODEL_PRICING`; `DEFAULT_TIER` must equal the global constants.
- No raw `os.getenv("*KEY*")` reads in `services/` — secrets come only from `services.shared.config.Settings`.
- `packages/shared/src/types/languages.generated.ts` must equal the output of `python -m services.shared.generate_language_ts`. Re-run it after changing `LANGUAGE_LABELS` or `RTL_LANGUAGES`.
- `SegmentStatus` (py) == TS `segmentStatusSchema`.

**Not enforced (known drift):** TS `projectStatusSchema` has `"completed"` which Python lacks (`ProjectStatus.COMPLETED = "archived"` — name/value disagree); `DocumentStatus` parity unguarded.

## Gotchas

- **`metadata_` trap:** `Document`/`Chapter`/`Segment` map the JSON column as `metadata_` (column name `"metadata"`). Assigning `metadata=` silently clobbers `Base.metadata`. A Pydantic schema read from these with `from_attributes=True` must use `metadata_` too.
- `MODEL_PRICING` is deliberately a superset of what's routed: entries can be priced-but-unrouted pending blind judging (e.g. the `tencent/hy-mt2-*` pair, whose pricing was user-supplied, not fetched live); `qwen/qwen3.8-max` is kept only to record a negative result. Presence ≠ adoption.
- Only 4 `MODEL_ROUTES` remain (`(ar,el)`, `(el,ar)`, `(el,mi)`, `(en,mi)`) — routes identical to `DEFAULT_TIER` are deleted, not kept. `(en,mi)` strong tier (gemini-3.7-flash) requires `reasoning.enabled=true`, handled by auto-retry in the OpenRouter client.
- `TranslationMemoryEntry.embedding` is `Vector(1536)`, hard-coupled to `text-embedding-3-small`; changing the embedding model needs a migration and nothing enforces the dimension match.
- Sync pool ceiling (15) caps `MAX_TRANSLATION_WORKERS` (12) — raise one without the other and you exhaust the pool.
- New ORM models must also be imported in `services/api/alembic/env.py` or autogenerate can't see them.
- `scripts.py` ordering is load-bearing: kana/Hangul tested **before** Han (ja/ko text contains Han chars; the kana/Hangul majority must win). Script families collapse to representatives: `fa`/`ur` → `"ar"`, `uk` → `"ru"`, all Latin → `"en"`. The Latin branch is the fallback — an unknown code **fails open** (`script_matches_language(text, "xx")` is True for any lettered text). `ja` requires kana; Kanji-only strings match `"zh"` not `"ja"`.
- `DEEPL_SUPPORTED` ⊂ `SUPPORTED_LANGUAGES` on purpose: the 16 Hy-MT2-coverage languages aren't in it (never verified live against DeepL `/languages`); they route through OpenRouter only.
- `"zh"` = Simplified. Traditional must be a separate `zh-Hant` code, never a toggle.
- Stale comment: `constants.py`'s `MAX_TRANSLATION_WORKERS` note points at `services/api/database.py`, which moved to `services/shared/db.py` (pool numbers still correct).
- `TranslationDirection` in `schemas.py` is dead code (el/en-era vestige).
