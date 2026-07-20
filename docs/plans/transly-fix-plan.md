# Transly Fix Plan

## Goal
Move the Transly MVP from "working demo" to production-ready by fixing correctness bugs, security gaps, architectural inconsistencies, and missing tests identified in the code review.

## Guiding Principles
- Preserve the existing architecture: Hexagonal/Clean Architecture, Pipeline, Event-Driven.
- Make minimal, focused changes per batch.
- Keep tests passing after every batch.
- Add tests for every fix where feasible.

---

## Phase 1 — Critical Correctness Fixes

### 1.1 Fix Translation Memory session lifecycle
**File**: `services/worker/tasks/translate_document.py`

**Problem**: `TranslationMemory` is instantiated inside a `with SyncSessionLocal() as tm_session:` block that closes before the session is used.

**Fix**: Create `TranslationMemory` inside the same session context as the translation loop, or keep the TM session open for the task duration.

**Approach**:
```python
with SyncSessionLocal() as session:
    tm = TranslationMemory(session)
    # ... rest of translation logic using tm inside this session
```

**Verification**: Add a worker test that mocks `EmbeddingClient` and calls `translate_document` end-to-end.

### 1.2 Fix blocking Valkey pub/sub in SSE
**File**: `services/api/progress.py`

**Problem**: `pubsub.get_message()` is synchronous and blocks the asyncio event loop.

**Fix**: Run `get_message` in `asyncio.to_thread`, or switch to an async Valkey client (`aredis`/`valkey` async support).

**Approach**:
```python
message = await asyncio.to_thread(
    pubsub.get_message, ignore_subscribe_messages=True, timeout=1.0
)
```

**Verification**: Create a test that subscribes to the SSE endpoint and receives a progress event.

### 1.3 Validate segment status updates
**File**: `services/api/routers/segments.py`

**Problem**: `SegmentUpdate.status` accepts any string.

**Fix**: Use `SegmentStatus` enum or a constrained Literal.

### 1.4 Verify segment ownership
**File**: `services/api/routers/segments.py`

**Problem**: `update_segment` checks the document exists but not that the segment belongs to it.

**Fix**: Join `Segment → Chapter → Document` and filter by `document_id`.

### 1.5 Fix feedback action logic
**File**: `services/api/routers/segments.py`

**Problem**: When both `target_text` and `status=approved` are sent, only "edit" is recorded.

**Fix**: Record a feedback event for each meaningful change (edit + status change).

---

## Phase 2 — Security Hardening

### 2.1 Sanitize uploaded filenames
**File**: `services/api/routers/documents.py`

**Problem**: Files are stored using the original filename, enabling path traversal.

**Fix**: Store files as `<uuid>_<safe_filename>` or just `<uuid>`; keep original name in DB.

### 2.2 Add project-level API authentication
**Files**: `services/api/main.py`, `services/api/routers/*.py`

**Problem**: No authentication; any client can access any project.

**Fix**:
- Add JWT or API-key middleware.
- Protect all project-scoped routes.
- For MVP, accept a simple project API key or bearer token.

### 2.3 Harden LLM prompt inputs
**Files**: `services/worker/router/prompts.py`, `services/worker/agents/*.py`

**Problem**: User-provided source text is inserted directly into prompts.

**Fix**:
- Add a prompt-separator pattern (`<SOURCE_TEXT>`).
- Escape or strip prompt-injection markers.
- Log suspicious inputs.

### 2.4 Tighten CORS in production
**File**: `services/api/main.py`

**Fix**: Read `CORS_ORIGINS` from env; default to `["http://localhost:3000"]`, not `["*"]`.

### 2.5 Add input size limits
**File**: `services/api/routers/segments.py`

**Fix**: Limit `target_text` length to a reasonable maximum (e.g., 10,000 chars).

---

## Phase 3 — Architecture & Reliability

### 3.1 Add Alembic migrations
**Files**: new `services/api/alembic/`

**Problem**: Tables are created with `Base.metadata.create_all()` on startup.

**Fix**:
- Initialize Alembic.
- Generate initial migration from current models.
- Remove `create_all` from lifespan; run migrations manually or on startup behind a flag.

### 3.2 Implement bounded concurrency for translation
**File**: `services/worker/tasks/translate_document.py`

**Problem**: Segments are translated sequentially.

**Fix**: Use `asyncio.Semaphore` or Celery chords/groups to translate N segments concurrently.

### 3.3 Add circuit breaker and fallback chain
**Files**: `services/worker/router/`

**Problem**: Only retries exist; no fallback between providers.

**Fix**:
- Create `TranslationGateway` facade.
- Add per-provider circuit breaker.
- Implement fallback: DeepL → OpenRouter model A → OpenRouter model B.

### 3.4 Stop flooding TM with unapproved examples
**File**: `services/worker/tasks/translate_document.py`

**Problem**: Every translated segment is added to TM.

**Fix**: Only add segments to TM when they are approved, or add as unapproved but use only approved examples for few-shot prompts.

### 3.5 Add structured logging
**Files**: `services/api/middleware.py`, worker tasks

**Problem**: `print()` statements; silent `except: pass`.

**Fix**: Use Python `logging` or `structlog`. Replace silent catches with `logger.exception`.

---

## Phase 4 — Testing & Observability

### 4.1 Add integration test for full pipeline
**File**: `services/api/tests/test_pipeline.py`

**Test**: Upload DOCX → parse → translate (mock LLM) → export DOCX.

### 4.2 Add router tests
**Files**: `services/api/tests/test_routers.py`

**Tests**: projects, documents, segments, glossary, dashboard endpoints.

### 4.3 Add TM/embedding tests
**File**: `services/worker/tests/test_translation_memory.py`

**Tests**: add, search, rerank with mocked embedding client.

### 4.4 Add progress SSE test
**File**: `services/api/tests/test_progress.py`

### 4.5 Add CI/CD workflow
**File**: `.github/workflows/ci.yml`

**Steps**: lint, type-check, run tests.

### 4.6 Add health check for DB/Valkey
**File**: `services/api/main.py`

**Fix**: `/ready` should verify PostgreSQL and Valkey connectivity.

---

## Phase 5 — Desktop & Deployment

### 5.1 Replace iframe desktop app
**File**: `apps/desktop/src/App.tsx`

**Problem**: Loads web app via iframe.

**Fix**: Build Next.js as static export and serve from Tauri, or embed the React app directly.

### 5.2 Production Docker improvements
**Files**: `infra/docker-compose.prod.yml`, `services/api/Dockerfile`, `services/worker/Dockerfile`

**Fixes**:
- Non-root user.
- Multi-stage builds.
- Pin base image digests.
- Add `trivy` scanning step.

### 5.3 Add nginx security headers
**File**: `infra/nginx.conf`

**Fix**: Add `X-Frame-Options`, `X-Content-Type-Options`, rate limiting zones.

### 5.4 Add database indexes
**File**: `services/api/models.py` / Alembic migration

**Indexes**: `segments(chapter_id, status)`, `documents(project_id)`, `translation_memory_entries(project_id)`, `glossary_entries(project_id)`.

---

## Execution Order

1. Phase 1.1, 1.2, 1.3, 1.4, 1.5 — critical correctness.
2. Phase 2.1, 2.2, 2.3 — security.
3. Phase 3.1 — migrations.
4. Phase 3.2, 3.3, 3.4, 3.5 — reliability/architecture.
5. Phase 4.* — tests and observability.
6. Phase 5.* — desktop and deployment.

## Verification

After each phase:
```bash
python -m pytest services/api/tests services/worker/tests -v
docker compose -f infra/docker-compose.yml config
```

## Definition of Done

- All critical and high-severity issues resolved.
- All existing tests pass; integration test added and passing.
- No silent `except: pass` without logging.
- Auth protects project routes.
- Migrations replace `create_all`.
- SSE is non-blocking.
- TM session lifecycle is correct.
