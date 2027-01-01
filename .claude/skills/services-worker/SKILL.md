---
name: services-worker
description: Map of services/worker — Celery tasks, parsers, translation router/gateway/clients, QA agents, translation memory, corpus tooling, evals, exporters, and the worker test suite. Use when changing the translation pipeline, routing, QA judging, parsing/segmentation, TM, or provider clients.
---

# services/worker — Celery worker

Run: `celery -A services.worker.celery_app worker -l info -P solo` (`-P solo` required on Windows). Tests: `python -m pytest services/worker/tests -v` (importing anything transitively constructs API `Settings`, so `tests/conftest.py` sets dummy keys first; `evals/` has no such defaults because it needs the real ones).

## Top level

| File | Purpose |
|---|---|
| `celery_app.py` | Celery app `"transly"`. **Task modules must be listed explicitly in `include=[...]`** — `tasks/` is a namespace package, so a new task module is silently unregistered unless added there. JSON-only, UTC, `task_time_limit=3600`, prefetch 1. |
| `embeddings.py` | `EmbeddingClient` over OpenRouter embeddings. Raises at construction without `OPENROUTER_API_KEY`; re-sorts results by `data[i]["index"]` (API doesn't guarantee order); no retry here (retry lives in `corpus/seed_tm.py`). |
| `translation_memory.py` | `TranslationMemory`: pgvector search (cosine, threshold 0.35, `approved_only=True` default), rerank via the `RERANK_MODELS` chain (walks the whole list; total failure falls back to raw vector order), `get_examples()` for few-shot. `search()` swallows embedding exceptions → silently degrades to zero examples. |
| `Dockerfile` | Two-stage, non-root. CMD concurrency `-c 4` (prefork processes) is independent of `MAX_TRANSLATION_WORKERS=12` (threads inside one task). |

## tasks/

- `parse_document.py` — parse → segment → `Segment` rows (`pending`). Romanian diacritic normalization gated on `source_language == "ro"` (Turkish uses cedilla forms legitimately). **Zero segments = return, not retry** (scanned PDF has no text layer; message names OCR). Other failures set `failed` + retry (countdown 60).
- `translate_document.py` — the main 650-line pipeline. Key facts:
  - `ThreadPoolExecutor(MAX_TRANSLATION_WORKERS=12)`, each thread its own `SyncSessionLocal`; ORM objects never cross threads — `TranslationJob` is a frozen snapshot to avoid `DetachedInstanceError`.
  - Segment pickup: outer query and `_translate_segment` guard both use `status in ("pending", "failed")` — **they must match** (a mismatch once made failed segments unretryable forever).
  - **Two-phase QA** (when `escalation_enabled` is off, the default): segments stay `pending` after translation; `_judge_pending_segments` batch-judges in chunks of `JUDGE_BATCH_SIZE=20`. A crash between phases re-translates rather than shipping unjudged output. Batch cost is apportioned (`/len(chunk)`), not measured per segment.
  - Shortcuts: `has_letters` false → skip entirely (`model_used="skipped:no-letters"`, 11% of a real book); `TranslationMemo` in-run exact-duplicate reuse (5%) — distinct from `TranslationMemory` (dict vs pgvector). Memo written only after success so failures are never remembered.
  - Per-stage timings recorded in `Segment.metadata_["timings_ms"]`; `_mark_segment_failed` writes `failure_reason` metadata.
  - `_status_for` / `_qa_flags_payload` / `_finish_segment` are the single derivation points for status/flags/metadata — don't fork them.

## router/

- `classifier.py` — `SegmentClassifier.classify()`: DeepL iff both langs in `DEEPL_SUPPORTED` + script matches source + not complex; else OpenRouter strong (complex) or cheap. `_is_complex` = >1000 chars, >3 newlines, ≥4 pipes/tabs. `tm_distance < TM_ROUTE_DOWN_THRESHOLD` (0.10) forces cheap. For DeepL strategies, `model` is the OpenRouter **understudy** (tier.cheap), never the literal `"deepl"` (that bug bypassed MODEL_ROUTES on quota exhaustion). `normalize_language_code` alias table deliberately omits `zh-Hant`, `pt-BR`, `fr-CA`, `es-419`/`es-MX` — folding them ships wrong variants.
- `gateway.py` — `TranslationGateway`: per-provider `CircuitBreaker` (threshold 3, recovery 60s, one lock shared by all 12 threads; half-open grants exactly one probe), fallback chain `[requested] + TRANSLATION_FALLBACK_MODELS` reordered by `ModelHealth` (rolling window of 20; unknown models optimistic 1.0 so configured order wins until evidence). DeepL cost = chars × `DEEPL_MILLI_CENTS_PER_CHAR`; OpenRouter cost = `round(usd * 100_000)` — `round`, not `int`, or sub-milli-cent calls truncate to 0. OpenRouter breaker records failure only after *every* model fails.
- `escalation.py` — `EscalateOnQaError` (retry once on error-severity flags), `NoEscalation` (default), `is_better_flags` (compares error/warning counts, ties keep incumbent). Gated by `ESCALATION_ENABLED=False` until per-pair FP rates are measured (old hallucination agent flagged 71% of Arabic segments).
- `prompts.py` — `build_translation_prompt` with glossary + TM few-shots; `_sanitize_user_text` strips injection patterns and is **also used by QA judges** — changing it changes judge prompts. Glossary keys here are `source`/`target` vs `source_term`/`target_term` in TerminologyAgent.
- `clients/openrouter.py` — retries (1/2/4s), `cache_control: ephemeral` breakpoint on system prompts (Qwen doesn't cache implicitly; measured 8.1x read discount), `reasoning: {enabled: false}` when `settings.reasoning_enabled` is off, with an auto-retry-without-flag for models whose 400 body says reasoning is mandatory (detected by substring, not model list). Null/empty 200 content raises so fallback takes over. Prefers OpenRouter's `usage.cost` over local estimates (estimates overstate cached calls ~10x).
- `clients/deepl.py` — separate **source vs target** language maps (DeepL accepts regional variants only as targets: source `EN`, target `EN-US`; source `ZH`, target `ZH-HANS`). Non-retryable statuses `{400,401,403,404,456}` fail fast; 456 raises distinct `DeepLQuotaExceeded` (retrying it once burned hours of backoff sleep across 1897 segments). Free vs Pro URL inferred from `":fx"` in the key.

## agents/ (QA)

- `pipeline.py` — `QAPipeline.run()` → `(flags, cost)`. Default agents: `[TerminologyAgent, ConsistencyAgent, CombinedJudgeAgent]`. An agent raising becomes an `info` flag — one broken agent can't fail a segment. QA cost kept separate from translation cost.
- `combined_judge.py` — fabrication + fluency in one call; `check_batch` up to 20 segments (536k→27k tokens on a real book). Emits flags under the *original* `fluency`/`hallucination` agent names (dashboard compat). Batch parse matches `[n]` markers, not line position; unanswered items re-judged individually; whole-batch failure falls back per-item. Cost via `threading.local()` (instance shared across pool threads). The fabrication exclusion list is load-bearing — don't shorten it.
- `hallucination.py` / `fluency.py` — standalone judges, superseded in the default pipeline, **kept for the eval harness** (per-judge confusion matrices). Thread-local cost reset before early returns.
- `consistency.py` — deterministic: length ratio 0.3–3.0, quote-count diff, untranslated-output detection via shared `services/shared/scripts.py` (identical target, or target still dominated by source script when scripts differ). Same-script pairs can't fire the script branch by design.
- `terminology.py` — regex word-boundary glossary check; unreliable for scripts without ASCII word boundaries (CJK, Arabic).
- `base.py` — `QAFlag`, abstract `QAAgent`, `verdict()` whole-word matcher (exists because "EYES" contains "YES").

## parsers/

- `base.py` — AST dataclasses + text repair: `repair_arabic_text` (word-initial reversed lam-alef only; diacritic-split words deliberately NOT joined — see `docs/research/arabic-intra-word-spacing.md`), `_repair_leading_bidi_mark`, `normalize_romanian_diacritics` (cedilla→comma-below, ro-only), `unwrap_hard_breaks` / `merge_wrapped_lines` (same problem at block vs paragraph level; unfixed hard breaks trip `_is_complex` and route to the strong model over typesetting). `_SENTENCE_ENDINGS` includes CJK + Arabic terminals. Continuation detection accepts `Ll` **or** `Lo` (Ll-alone silently no-op'd for Hangul/Han/Arabic/Hebrew).
- `pdf_parser.py` — PyMuPDF; margin-band repeated-header stripping (band 10%, repeat threshold 40%, compares repaired+normalized text, drops only occurrences inside the band), heading detection by median font ratio 1.15 (caseless scripts never fire `isupper()`), `max_pages` for tests. Headings stored both as `chapter.title` AND a `style="heading"` Paragraph — title-only headings would export untranslated.
- `docx_parser.py` — styles starting `heading`/`title` break chapters; tables/footnotes/headers/inline formatting not extracted.
- `segmenter.py` — sentence-packing to `max_length=1000`. Has a no-trailing-space CJK alternative (Chinese puts nothing after `。`).
- `parser_factory.py` — class-level singleton parser list; parsers must stay stateless.

## corpus/ (operator CLIs, not Celery tasks)

- `align_vpl.py` — joins two verse-per-line texts on `BOOK c:v` reference (never position), skips placeholders, drops <15-char verses.
- `seed_tm.py` — bulk TM seeder: batched embeddings + retry, resumable, dedupes against DB and within-file, inserts `approved=1` (search filters approved by default — unapproved rows would be invisible). Deliberately bypasses `TranslationMemory.add()` (one HTTP call + commit per row).

## evals/ (live, paid — excluded from CI)

- `run_quality.py` — blind multi-model translation scoring per pair; run explicitly with `pytest services/worker/evals -m eval` or as a module. Records erroring models as failures (a model that drops requests is unusable regardless of score); per-case seeded RNG for reproducibility; `_score_batch` returns `None` per unscoreable candidate instead of raising.
- `run_qa.py` — judge-model confusion matrices over the hand-labelled sets; exercises the split Fluency/Hallucination agents (why they still exist).
- `datasets/` — 16 quality sets (50 rows each) + hallucination/fluency labelled sets; README documents schema and labelling rules ("never silently edit a label without re-verifying"). `test_evals_datasets.py` schema-checks every file, by filename suffix.

## exporters/

- `docx_exporter.py` — rebuilds DOCX from chapters/segments in index order; heading segments → `add_heading`. `_xml_safe` strips control chars (one stray char from an LLM crashed whole exports via lxml); `os.makedirs` guarded against bare filenames (`dirname("out.docx") == ""`).

## tests/ — what guards what

| File | Guards |
|---|---|
| `test_classifier.py` | Routing per language (incl. the 16 Hy-MT2 languages → OpenRouter DEFAULT_TIER), complexity, TM route-down, alias table + deliberate non-foldings, the `"deepl"`-as-model regression. |
| `test_gateway.py` | Cost rounding, DeepL→OpenRouter fallback, health ordering, circuit-breaker concurrency (200-thread), half-open single-probe, breaker stops dead DeepL after 3 tries. |
| `test_parsers.py` | Arabic repairs, margin-header stripping, wrapped-line merging, caseless heading detection. One test parses a PDF it generates; no real book is tested. |
| `test_qa_agents.py` | Verdict whole-word matching, consistency script checks, pipeline cost attribution + agent-failure tolerance. |
| `test_token_savings.py` | Every saving in `docs/research/token-consumption.md`: has_letters, combined judge single-call, batch judge marker matching, cache_control breakpoint. |
| `test_single_source_of_truth.py` | Model ids/URLs/credentials only in `services/shared/models.py` / Settings; pricing coverage; py↔TS language + SegmentStatus parity. |
| `test_deepl_language_codes.py` | Source/target map asymmetry, 456 fail-fast vs 5xx retry. |
| `test_translate_segment_retry.py` | `failed` segments actually retried; `translated` untouched. |
| `test_scripts.py`, `test_segmenter.py`, `test_docx_exporter.py`, `test_escalation.py`, `test_openrouter_client.py`, `test_corpus_align.py`, `test_translation_memory.py`, `test_eval_scoring.py`, `test_evals_datasets.py` | Per-module regressions as named. |
