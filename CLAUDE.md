# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Where to go for each task — folder skills

Every major folder has a skill in `.claude/skills/` documenting its contents, per-file purposes, and gotchas. **Load the matching skill before working in a folder** — they record traps (regex-scraped lockstep tests, inverted middleware order, `metadata_` vs `metadata`) that are invisible from the code alone.

| Task involves… | Folder | Skill |
|---|---|---|
| UI pages/components, React Query, API client, SSE consumption, project-key caching | `apps/web` | `apps-web` |
| Desktop bundle, Tauri config/CSP, Rust crate | `apps/desktop` | `apps-desktop` |
| TS language lists, zod schemas, status enums, API response types | `packages/shared` | `packages-shared` |
| Shared React components (Button), Tailwind purging | `packages/ui` | `packages-ui` |
| Endpoints, auth, middleware, rate limiting, uploads/exports, migrations, API tests | `services/api` | `services-api` |
| Model ids/pricing/routes, Python language constants, ORM models, DB engines, script detection | `services/shared` | `services-shared` |
| Translation pipeline, routing, gateway/circuit breakers, QA agents, parsers, TM, corpus, evals, worker tests | `services/worker` | `services-worker` |
| Docker Compose, nginx, CI workflow, root build files, env vars | `infra` + root | `infra` |
| Design plans, rejected patterns, measured research (tokens, Arabic PDFs) | `docs` | `docs` |

Cross-cutting tasks load several: adding a language touches `services-shared`, `packages-shared`, `services-worker` (classifier aliases + script rules), and possibly `apps-web`; a new endpoint usually touches `services-api` and `packages-shared` (response types) and `apps-web` (client). Before proposing architectural changes, check `docs` — several patterns were already evaluated and rejected with documented reversal triggers.

## Commands

### Monorepo (pnpm + Turbo)
- `pnpm install` — install all workspace deps
- `pnpm dev` — run all `dev` pipelines (web app on `http://localhost:3000`)
- `pnpm build` — build all packages/apps
- `pnpm lint` — lint all packages/apps
- `pnpm test` — run JS/TS tests via Turbo

### Backend (Python, run from repo root)
- `docker compose -f infra/docker-compose.yml up -d postgres valkey` — infra only
- `docker compose -f infra/docker-compose.yml up -d` — full stack (Postgres+pgvector, Valkey, API, worker)
- `cd services/api && alembic upgrade head` — apply DB migrations (**required** — the API no longer auto-creates tables)
- `uvicorn services.api.main:app --reload --port 8000` — run API
- `celery -A services.worker.celery_app worker -l info -P solo` — run worker (`-P solo` required on Windows)

### Tests
- `python -m pytest services/api/tests services/worker/tests -v` — full backend suite
- `pytest services/worker/tests/test_classifier.py -v` — single file example
- `pytest services/api/tests/test_routers.py::test_name -v` — single test example
- Live model evals live in `services/worker/evals/` and are deliberately NOT part
  of the suite (they pay for tokens); CI runs only the dataset schema check.
- QA escalation is gated behind the `ESCALATION_ENABLED` setting (default off)
  until per-pair false-positive rates are measured with the eval harness.

### Desktop
- `cd apps/web && pnpm build` — build static export first (Tauri serves it)
- `cd apps/desktop && pnpm tauri dev` — run desktop app

## Architecture Overview

Transly is a book/document translation platform (currently `el`, `en`, `sv`, `ar`, `ko`, `zh`, `ro`, `fr`, `mi`, `es`, `ja`, `de`, `it`, `pt`, `ru`, `tr`, `th`, `vi`, `hi`, `pl`, `cs`, `nl`, `uk`, `he`, `fa`, `ur`; `zh` means Simplified Chinese) with a Next.js web app, a Tauri desktop shell, a FastAPI backend, and Celery workers. It's a pnpm/Turbo monorepo:

```
apps/web        Next.js 14 App Router frontend
apps/desktop    Tauri shell serving the exported web static build
packages/shared TS types/validation shared between web and desktop
packages/ui     Shared React components
services/api    FastAPI backend (async SQLAlchemy, Alembic, Pydantic v2)
services/worker Celery tasks: parsing, translation routing, QA, TM
services/shared Python constants/schemas shared by api + worker
```

### Document processing pipeline

1. **Upload** (`services/api/routers/documents.py`) stores the file and enqueues `services.worker.tasks.parse_document`.
2. **Parse** (`services/worker/tasks/parse_document.py`): `ParserFactory` (DOCX/PDF) builds a chapter/paragraph AST, `Segmenter` splits paragraphs into `Segment` rows (status `pending`).
3. **Translate** (`services/worker/tasks/translate_document.py`), triggered via the `/translate` endpoint, processes pending segments with bounded thread concurrency (`MAX_TRANSLATION_WORKERS = 12`), each on its own DB session:
   - `SegmentClassifier` (`services/worker/router/classifier.py`) picks DeepL vs. an OpenRouter model based on language support, script-matching, and complexity heuristics (length, line breaks, tabular content).
   - `TranslationMemory` (`services/worker/translation_memory.py`) fetches pgvector nearest-neighbor examples, reranked through the `RERANK_MODELS` chain in `services/shared/models.py`, for few-shot prompting.
   - `TranslationGateway` (`services/worker/router/gateway.py`) executes the call with a per-provider in-memory `CircuitBreaker` and an OpenRouter model fallback chain; DeepL failures fall through to OpenRouter.
   - `QAPipeline` (`services/worker/agents/pipeline.py`) runs terminology/consistency/fluency/hallucination agents; any error/warning flag sets segment status to `qa_flagged`, otherwise `translated`. Individual agent exceptions are captured as `info`-severity flags rather than failing the segment.
4. **Review**: human approves/edits/rejects segments in the web editor (`segment-editor.tsx`); approvals feed `SegmentFeedback` and can populate TM as `approved` entries.
5. **Export**: `services/worker/exporters/docx_exporter.py` reconstructs a DOCX from translated segments.

Real-time progress: workers publish JSON events to Valkey pub/sub channels `document:{id}:progress` (`services/api/progress.py::publish_progress`); the API exposes this as SSE at `GET /documents/{id}/progress`, consumed by the frontend via `subscribeToProgress` (`apps/web/lib/api.ts`) using `EventSource`.

### Auth model

No user login for project-scoped resources. Each project has a deterministic API key derived via HMAC-SHA256 of the project ID + `SECRET_KEY` (`services/api/auth.py::derive_project_key`), checked with constant-time comparison. The frontend caches this key in `localStorage` (`apps/web/lib/auth.ts`) and sends it as a Bearer token on project/document/segment/glossary routes. `GET /projects/{id}` is intentionally public so a lost key can be recovered — treat this as a known gap, not a bug, unless asked to harden it.

### Adding a new language

Requires touching multiple files in lockstep — don't just add to one constants file:
1. Add it to `LANGUAGE_LABELS` in `services/shared/constants.py`, and to `RTL_LANGUAGES` there if it is right-to-left.
2. Run `python -m services.shared.generate_language_ts` to update the TypeScript copy. Never edit `languages.generated.ts` by hand.
3. If DeepL supports it, add to `DEEPL_SUPPORTED` and add a mapping in `services/worker/router/clients/deepl.py`.
4. Add a script-detection rule in `services/shared/scripts.py` (shared by the classifier and QA's ConsistencyAgent) unless the language is Latin-script, which the generic branch already accepts. Also add normalization aliases in `SegmentClassifier.normalize_language_code` (`services/worker/router/classifier.py`).
5. Update/add tests, then run the backend suite.

### Middleware/security stack (`services/api/middleware.py`, applied in `main.py`)

Order matters: CORS → `SecurityHeadersMiddleware` → `RequestLoggingMiddleware` → `RateLimitMiddleware` (`RATE_LIMIT_PER_MINUTE`, default 120 per IP, via Valkey; fails open with a logged exception if Valkey is unreachable) → `BodySizeLimitMiddleware` (cuts off uploads before the multipart parser spools them to disk). Starlette runs the last one registered first, so `main.py` lists them in reverse.

### Config

`services/shared/config.py::Settings` (pydantic-settings, reads `.env`) is the single source of DB/Valkey/Celery URLs, `secret_key`, and provider API keys. Don't hardcode these elsewhere.
