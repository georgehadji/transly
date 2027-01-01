---
name: services-api
description: Map of services/api — the FastAPI backend (routers, auth, middleware, SSE progress, Alembic migrations, tests). Use when adding/changing endpoints, auth, rate limiting, uploads/exports, migrations, or API tests.
---

# services/api — FastAPI backend

Async SQLAlchemy + Pydantic v2. Run: `uvicorn services.api.main:app --reload --port 8000` from repo root. Migrations: `cd services/api && alembic upgrade head` — **required**, the app never creates tables. All imports are absolute (`services.*`), so the repo root must be on `sys.path`.

## Files

| File | Purpose |
|---|---|
| `main.py` | App entry: lifespan (disposes engine on shutdown), middleware + 6 routers, `GET /health` (static) and `GET /ready` (probes DB + Valkey → 503 with a fixed message; the cause is only logged, since the route is public). |
| `config.py` | `Settings` (pydantic-settings, reads repo-root `.env` via absolute path) — single source of DB/Valkey/Celery URLs, secrets, provider keys, `escalation_enabled`, `reasoning_enabled`, `admin_api_key`. **Rejects placeholder/short (<32 char) `SECRET_KEY` at import time** — app, worker, and Alembic all fail fast without a real key. Unknown `.env` keys are ignored, because `.env` also holds `POSTGRES_*` for the prod compose file; a misspelt setting therefore falls back to its default silently. Tests must pass `_env_file=None`. |
| `auth.py` | The whole auth model: `derive_project_key` = `transly_{id}_{HMAC-SHA256(secret_key, project_id)[:32]}`; `verify_project_key` (constant-time; 401 missing / 403 wrong); `require_admin_key` returns **404 when `admin_api_key` unset** (hides the route). No users, no sessions; keys are deterministic — rotating `SECRET_KEY` invalidates all of them. |
| `middleware.py` | `SecurityHeadersMiddleware`, `BodySizeLimitMiddleware` (the multipart parser spools the whole body to disk before auth or handler code runs, so this is the only effective upload cap), `RateLimitMiddleware` (Valkey INCR+TTL per IP/min, **fails open** on any exception), `RequestLoggingMiddleware`. Keys on `request.client.host` deliberately, NOT `X-Forwarded-For` (was spoofable). Behind a proxy, uvicorn sets that value from the header for peers in `FORWARDED_ALLOW_IPS`; unset, all clients share one bucket. |
| `crud.py` | Thin async data-access over `services.shared.models_db`. `get_document`/`get_glossary_entry` do **not** filter by project — callers own the ownership check. Uses `metadata_` (see shared-kernel trap). |
| `progress.py` | SSE: workers call `publish_progress(document_id, event)` → Valkey pub/sub `document:{id}:progress`; `GET /documents/{id}/progress` streams it. Auth via `?token=` query param (EventSource can't set headers). Blocking pubsub reads offloaded with `asyncio.to_thread`. |
| `requirements.txt` | Fully pinned, runtime only (test and lint tools are in root `requirements-dev.txt`). `python-magic` needs system `libmagic`; on Windows `python-magic-bin` replaces it and bundles the DLL. |
| `Dockerfile` | Two-stage, non-root user. **CMD runs `alembic upgrade head` before uvicorn** — replicas race to migrate. Build context = repo root. |

## Routers (`routers/`)

| Router | Prefix / auth | Notes |
|---|---|---|
| `projects.py` | `/projects` — `POST` and `GET /{id}` **unauthenticated** (intentional: key recovery; UUID unguessability is the access control). `GET ""` list is admin-key-gated (404 when unset). Create/get responses include the derived `api_key`. | Language 422s come from `ProjectCreate` in `services/shared/schemas.py`. |
| `documents.py` | `/projects/{project_id}/documents`, router-level `require_project_key` | Upload (`.docx`/`.pdf`; size from `settings.max_upload_size_mb` and magic bytes are checked before anything is written to storage) → enqueues `parse_document`. libmagic answers `application/octet-stream` for ordinary `.docx` files on Windows, so that answer is confirmed by file signature, not rejected; `/translate` (only from status `ready`/`failed`) → enqueues `translate_document`; `/export` (POST, returns `FileResponse`) runs sync DOCX render in `asyncio.to_thread`. Imports `services.worker.celery_app` — couples API image to worker code. |
| `segments.py` | `/documents/{document_id}/segments`, auth via document→project resolution (unknown doc = 404 **before** auth — an existence oracle) | `GET` lists all segments (no pagination); `PATCH` updates text/status, writes `SegmentFeedback`, and on approval adds to TM via thread + sync session (TM failure only logged, never fails the request). |
| `glossary.py` | `/projects/{project_id}/glossary`, project-key | CRUD; no update endpoint, no bulk import. Delete verifies ownership. |
| `dashboard.py` | `/projects/{project_id}/dashboard`, project-key | Costs in **milli-cents**. Terminology variance = one unindexed `ILIKE` scan per glossary entry (N+1, expensive on big books). Pure helpers `extract_rendering`/`build_terminology_variance` are unit-tested. |

## Middleware order — the trap

Starlette applies `add_middleware` in **reverse** registration order, so `main.py` registers CORS last to make it outermost. Runtime outermost→innermost: CORS → SecurityHeaders → RequestLogging → RateLimit → BodySizeLimit. CORS and the security headers must stay outside the limiter, or browsers cannot read its 429s. `BodySizeLimit` must stay innermost: it raises `HTTPException` from `receive`, which only the route layer turns into a 413.

## Alembic (`alembic/`)

- `env.py` imports every ORM model (noqa F401) so autogenerate sees them, and overrides the URL with `settings.database_sync_url` (psycopg2, not asyncpg). Migrations fail fast on a weak `SECRET_KEY`.
- `versions/001_initial_schema.py` — creates all 8 tables + `CREATE EXTENSION vector` (needs a role that can do that). UUID defaults are client-side, not server defaults.
- `versions/002_qa_cost.py` — adds `segments.qa_cost` (`NOT NULL server_default '0'`); historical QA spend backfills to 0.
- Run from `services/api` (that's what `prepend_sys_path = ../..` assumes).

## Tests (`tests/`)

All DB/Valkey access is mocked — no test touches real Postgres/Valkey (CI provides them for the worker suite's benefit).

| File | Covers |
|---|---|
| `conftest.py` | Shared `client` fixture with **auth dependency-overridden off** and Valkey mocked. The fake Valkey makes the rate limiter fail open — the counting path is never exercised through this fixture. |
| `test_auth_hardening.py` | The security-regression suite: secret-key validation, admin-listing 404/401/403/200 matrix, key derivation changes with secret. Re-enables auth by monkeypatching `auth.settings`. |
| `test_rate_limit_middleware.py` | Standalone app with a fake Valkey doing real INCR/TTL bookkeeping; proves `X-Forwarded-For` rotation can't bypass the limit. Note the `build_middleware_stack()` trick to inject the client into the live middleware instance. |
| `test_task_queue.py` | Loads the real broker transport; every other test mocks `send_task`, which hid a missing dependency. |
| `test_upload_limits.py` | Upload size and type checks against real file bytes, and that rejected files never reach storage. |
| `test_routers.py` | Router CRUD paths, `_sanitize_filename` traversal, `.doc` conversion hint, translate-status gating, language validation (uses `"xx"` as the unsupported code — `fr` and `de` both previously got promoted out from under this test). |
| `test_main.py` / `test_config.py` / `test_progress.py` / `test_dashboard.py` / `test_pipeline.py` | Health/ready, Settings validation, SSE generator, terminology-variance helpers, upload/translate enqueue paths. |

Run: `python -m pytest services/api/tests -v` (use `python -m pytest`, not the bare `pytest` binary). `conftest.py` sets dummy `SECRET_KEY` and provider keys before importing the app, so no `.env` is needed.
