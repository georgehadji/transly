# Transly

Book and document translation platform combining machine translation, LLM routing, and human review. Documents are parsed into segments, routed per-segment to the cheapest provider that can handle them, checked by automated QA judges, and surfaced to a human reviewer before export.

Built for long-form work — books, not strings. A 2,000-segment manuscript is the design target.

---

## Contents

- [Features](#features)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Local development](#local-development)
- [Testing](#testing)
- [Deployment](#deployment)
- [Adding a language](#adding-a-language)
- [Corpus tooling](#corpus-tooling)
- [Security model](#security-model)
- [Project structure](#project-structure)

---

## Features

**Translation**
- DOCX and text-layer PDF parsing into a chapter/paragraph AST, then language-aware segmentation
- Per-segment routing between DeepL and OpenRouter based on language support, script detection, and complexity heuristics
- Per-language-pair model tiers, with a health-ranked fallback chain and per-provider circuit breakers
- Translation memory: pgvector nearest-neighbour search, reranked for few-shot prompting
- Per-project glossary enforced in prompts and QA

**Quality**
- QA judges for terminology, consistency, fluency, and hallucination, batched to amortise prompt overhead
- Flagged segments surface to a human reviewer rather than shipping silently
- Optional escalation: re-translate QA-flagged segments on the strong tier (off by default, see [Configuration](#configuration))
- Cost accounting split between translation and QA spend, per segment

**Interface**
- Next.js web editor: inline segment editing, approve/reject, QA flag display, RTL rendering
- Live progress over Server-Sent Events backed by Valkey pub/sub
- Dashboard: cost, quality, model performance, terminology variance
- Tauri desktop shell wrapping the web build
- DOCX export reconstructed from translated segments

**Languages** — Greek (`el`), English (`en`), Swedish (`sv`), Arabic (`ar`), Korean (`ko`), Simplified Chinese (`zh`), Romanian (`ro`), French (`fr`), Māori (`mi`), Spanish (`es`), Japanese (`ja`), German (`de`), Italian (`it`), Portuguese (`pt`), Russian (`ru`), Turkish (`tr`), Thai (`th`), Vietnamese (`vi`), Hindi (`hi`), Polish (`pl`), Czech (`cs`), Dutch (`nl`), Ukrainian (`uk`), Hebrew (`he`), Persian (`fa`), Urdu (`ur`). Adding another is a defined, tested procedure — see [Adding a language](#adding-a-language).

---

## Architecture

pnpm/Turbo monorepo. Two Python processes (API and worker) share one Postgres schema through a common kernel.

```mermaid
flowchart LR
    subgraph Client
        W[Next.js web] --- D[Tauri desktop]
    end
    W -->|REST + SSE| A[FastAPI]
    A -->|enqueue| Q[(Valkey<br/>broker)]
    Q --> K[Celery worker]
    A --- P[(Postgres<br/>+ pgvector)]
    K --- P
    K -->|progress events| Q
    Q -->|pub/sub| A
    K --> DL[DeepL]
    K --> OR[OpenRouter]
```

### Document pipeline

1. **Upload** stores the file and enqueues `parse_document`.
2. **Parse** builds a chapter/paragraph AST via a parser Strategy (DOCX, PDF), then segments it. Segments start `pending`.
3. **Translate** processes pending segments with bounded thread concurrency (`MAX_TRANSLATION_WORKERS = 12`), each thread on its own DB session:
   - `SegmentClassifier` picks DeepL or an OpenRouter tier from language support, script match, and complexity.
   - `TranslationMemory` supplies reranked few-shot examples.
   - `TranslationGateway` executes with per-provider circuit breakers and a health-ordered fallback chain; DeepL failures fall through to OpenRouter.
   - Exact duplicates within a run are served from an in-memory memo rather than re-translated.
4. **Judge** runs QA in batches of `JUDGE_BATCH_SIZE = 20`, setting each segment to `translated` or `qa_flagged`. Batching is the main token saving: the judge's fixed instructions dominate per-segment cost.
5. **Review** — a human approves, edits, or rejects. Approvals feed both the feedback table and translation memory.
6. **Export** reconstructs a DOCX from translated segments.

Segment status is one of `pending`, `translated`, `qa_flagged`, `approved`, `rejected`, `locked`, `failed`. A segment that exhausts every provider is marked `failed` and retried on the next run rather than being stranded.

### Models

Defined in one place, `services/shared/models.py` — a test fails if a model id appears anywhere else.

| Role | Model |
|---|---|
| Cheap tier (default) | `qwen/qwen3.7-plus` |
| Strong tier (default) | `qwen/qwen3.7-max` |
| Fallback chain | `openai/gpt-5.6-terra` → `anthropic/claude-sonnet-5` → `openai/gpt-4o` |
| QA judge | `qwen/qwen3.7-plus` |
| Embeddings | `openai/text-embedding-3-small` |
| Rerankers | `cohere/rerank-4-fast` → `rerank-4-pro` → `voyageai/rerank-2.5-lite` → `rerank-2.5` → `cohere/rerank-v3.5` → `qwen/qwen3-reranker-8b` |

Specific language pairs override the default tiers via `MODEL_ROUTES`.

---

## Quick start

Requires Docker, Node 20+, pnpm, and Python 3.12.

```bash
cp .env.example .env
```

Set `OPENROUTER_API_KEY`, `DEEPL_API_KEY`, and a `SECRET_KEY` of at least 32 characters. The API validates `SECRET_KEY` at import time and refuses to start on a placeholder.

```bash
docker compose -f infra/docker-compose.yml up -d
```

Apply migrations — **required**. The API does not create tables:

```bash
cd services/api && alembic upgrade head
```

Then start the web app:

```bash
pnpm install
pnpm dev
```

Open <http://localhost:3000>. For the desktop shell, build the web export first, then `cd apps/desktop && pnpm tauri dev`. To package it, run `pnpm tauri build` there with `NEXT_PUBLIC_API_URL` set to your API, and add the desktop origin to `CORS_ORIGINS` (see `.env.example`).

---

## Configuration

All settings load through `services/shared/config.py` (pydantic-settings, reads `.env`). Do not read these from the environment elsewhere — a test enforces it.

| Variable | Purpose |
|---|---|
| `OPENROUTER_API_KEY` | LLM translation, QA, embeddings, reranking |
| `DEEPL_API_KEY` | DeepL provider |
| `DATABASE_URL` / `DATABASE_SYNC_URL` | Async (API) and sync (worker, Alembic) Postgres URLs |
| `VALKEY_URL` | Progress pub/sub and rate limiting |
| `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` | Task queue (separate Valkey databases) |
| `SECRET_KEY` | HMAC key deriving project API keys — min 32 chars, validated at startup |
| `ADMIN_API_KEY` | Gates project listing; the route 404s when unset |
| `STORAGE_PATH` | Uploaded and exported document storage |
| `CORS_ORIGINS`, `LOG_LEVEL`, `MAX_UPLOAD_SIZE_MB`, `RATE_LIMIT_PER_MINUTE` | Standard operational settings |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Read only by the production compose file, which requires the password |

`ESCALATION_ENABLED` is off by default. Escalation re-translates QA-flagged segments on the strong tier, which is only worth it where the judge's false-positive rate is known — against an earlier hallucination agent, 71% of Arabic segments carried a spurious error flag. Measure a pair with the eval harness before enabling it.

---

## Local development

Run infrastructure in Docker and the Python services on the host:

```bash
docker compose -f infra/docker-compose.yml up -d postgres valkey

pip install -r requirements-dev.txt

cd services/api && alembic upgrade head && cd ../..

uvicorn services.api.main:app --reload --port 8000
celery -A services.worker.celery_app worker -l info -P solo   # separate terminal
```

`-P solo` is required on Windows; Celery's default pool does not work there.

If port 5432 is already taken, `POSTGRES_PORT=5433 docker compose -f infra/docker-compose.yml up -d postgres valkey` and set the ports in your `DATABASE_URL` to match.

---

## Testing

```bash
pnpm test                                                  # JS/TS via Turbo
python -m pytest services/api/tests services/worker/tests -v
ruff check services
```

The backend tests set their own dummy keys, so they need neither a `.env` nor running containers.

CI runs ruff plus the full backend suite against live Postgres and Valkey service containers, and lints, tests, and builds the frontend.

Live model evaluations in `services/worker/evals/` are deliberately excluded from the suite — they spend real tokens. Run them explicitly when tuning a language pair.

---

## Deployment

```bash
cp .env.example .env     # production secrets, DB password, API keys
docker compose --env-file .env -f infra/docker-compose.prod.yml up -d
```

A one-shot `migrate` service applies database migrations before the API and worker start. Outside compose, run `alembic upgrade head` as a deploy step: the API image does not.

The production compose file exposes no database, cache, API, or worker ports — only nginx publishes, and everything else is reached through it.

---

## Adding a language

Language support is pair-agnostic: adding a code enables every pair involving it. The TypeScript list is generated from the Python one, and a test fails if it is out of date.

1. Add the ISO-639-1 code to `LANGUAGE_LABELS` in `services/shared/constants.py`, and to `RTL_LANGUAGES` there if it is right-to-left.
2. Run `python -m services.shared.generate_language_ts` from the repo root and commit the result.
3. If DeepL supports it, add the code to `DEEPL_SUPPORTED` and map it in both direction tables in `services/worker/router/clients/deepl.py`. DeepL accepts regional variants only as targets, so the source and target maps differ.
4. Add a script-detection rule to `services/shared/scripts.py` unless the language is Latin-script, which the generic branch already accepts.
5. Add normalisation aliases to `SegmentClassifier.normalize_language_code`. Do not fold a regional variant onto a base code when the provider treats them as distinct targets — `fr-CA` and `es-419` are deliberately absent for this reason.
6. Add tests and run the backend suite.

---

## Corpus tooling

`services/worker/corpus/` bulk-seeds translation memory from parallel corpora — useful for priming a language pair before any human review exists.

```bash
python -m services.worker.corpus.align_vpl SOURCE.txt TARGET.txt --out pairs.jsonl
python -m services.worker.corpus.seed_tm pairs.jsonl --project-id UUID
```

`align_vpl` joins two verse-per-line texts on their reference rather than by position, so a verse missing from one edition cannot shift every later pairing. `seed_tm` batches embeddings, is resumable, and dedupes on source *and* target so variant renderings survive.

Two things to know: translation memory is scoped per project, so a corpus seeded into one project is invisible to another; and parallel editions can disagree on versification, which silently pairs the wrong text if not excluded.

---

## Security model

Project-scoped resources use no user login. Each project has a deterministic API key derived by HMAC-SHA256 over the project id and `SECRET_KEY`, compared in constant time. The frontend caches it in `localStorage` and sends it as a bearer token.

Middleware, applied in order: CORS → security headers → request logging → rate limiting (`RATE_LIMIT_PER_MINUTE`, default 120 per IP, via Valkey, failing open with a logged exception if Valkey is unreachable) → request body size limit.

Uploads are checked for size and magic bytes before they reach storage, and filenames are sanitised against path traversal.

**Known gap:** `GET /projects/{id}` is intentionally public so a lost key can be recovered, which means anyone holding a project UUID can read that project's key. This is a deliberate trade-off for a single-tenant deployment and is not appropriate for multi-tenant use. Project *listing* is separately gated behind `ADMIN_API_KEY`.

---

## Project structure

```
apps/
  web/                 Next.js 14 App Router frontend
  desktop/             Tauri shell serving the exported web build
packages/
  shared/              Types and zod schemas for the web app
  ui/                  Shared React components
services/
  api/                 FastAPI: routers, auth, CRUD, middleware, migrations
  worker/              Celery: parsers, router, agents, exporters, corpus
  shared/              Shared kernel: ORM models, DB engines, constants,
                       model registry, script detection
infra/                 Compose files and nginx config
docs/plans/            Design and remediation plans
```

`services/shared` is a shared kernel: both processes depend on it, and neither imports the other's internals. Note that `services/shared/models.py` holds the LLM model registry while `services/shared/models_db.py` holds the ORM models — related names, unrelated concerns.

---

## License

MIT.
