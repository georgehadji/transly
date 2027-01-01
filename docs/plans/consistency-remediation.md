# Consistency & Pre-existing Defect Remediation Plan

Derived from a full-repository read (2026-08-21) performed while writing the
per-folder skills in `.claude/skills/`. Every finding below was verified against
the primary source file, not inferred from documentation — several long-standing
doc claims turned out to be stale, and those are corrected here too.

Ordering principle, inherited from `architecture-remediation.md`:
**correctness before contracts, contracts before boundaries, boundaries before
hygiene.** A production deployment that silently drops progress streams costs
more than a dead enum does. Each item names the finding it closes, the files, the
diagnosis with line references, the shape of the diff, and the one check that
fails if the change is wrong.

Two framing notes:

- This plan deliberately **does not** touch translation output, routing tiers, or
  prompt text. Nothing here should move a quality metric. If a diff does, it has
  done something it was not asked to do.
- Phase 1 is the largest section because it is the answer to "the
  inconsistencies": a family of drift defects that share one root cause — the
  same fact written in two languages with only a partial guard. The fix is
  structural (generate or enforce), not a one-time reconciliation.

---

## Paradigm decisions per module

The brief asked for the optimal paradigm per module. As in the previous plan,
this table records what **stays** as much as what changes — "leave it alone" is
the cheapest correct answer and needs stating so nobody refactors it later out of
tidiness. Only the rows marked **Change** carry work items.

| Module | Paradigm | Decision |
|---|---|---|
| `worker/parsers/` | Strategy + Factory | **Keep.** ABC + factory list is textbook and correct. |
| `worker/agents/` | Chain of fail-soft handlers | **Keep.** Per-agent `try/except` → `info` flag is the right isolation. |
| `worker/router/` | Strategy (decide) / Facade (execute) | **Keep the split.** Provider `Protocol` still deferred — two providers, no third planned. |
| `worker/tasks/` | Staged pipeline, plain functions | **Keep.** Procedural is correct for a linear pipeline; the Phase 1 refactor already landed. |
| `CircuitBreaker` / `ModelHealth` | Guarded mutable state | **Keep.** Locks landed in `0c6a4f4`; concurrency tests cover it. |
| `services/shared/` | Shared kernel | **Change (2.1).** Kernel currently imports `services.api.config` — the one remaining inverted edge. |
| Language constants | Mirrored literals + regex guard | **Change (1.1).** Replace mirroring with **generated artifact + drift check**. Pure data should not be hand-copied across languages. |
| Status enums | Hand-written, semantic | **Keep hand-written, extend the guard (1.2).** These carry meaning; generate nothing, but parity-test all three, not one. |
| Model registry | Single source + meta-test | **Keep, close the scanner hole (1.3).** Derive the vendor set from the registry instead of hardcoding it. |
| `api/middleware.py` | `BaseHTTPMiddleware` | **Keep the shape, extract a pure resolver (0.2).** Client identity becomes a testable pure function, not inline logic. |
| `api/routers/documents.py` upload | Procedural validation | **Change to a bounded stream (0.3).** Validate while writing, not after. No validator framework — a chunk loop with a cap. |
| `api/config.py` | pydantic-settings singleton | **Move to the kernel (2.1)**, re-export for compatibility. Dependency inversion, mechanical. |
| `api/routers/dashboard.py` | CQRS read model | **Keep inline queries.** Still a legitimate read model. Fix only the N+1 (2.5). |
| `apps/web` data layer | Server-state via React Query | **Change (2.3).** Introduce a query-key factory; string-literal keys have already caused one live cache-miss bug. |
| `packages/shared` | DTO contracts | **Keep, plus the generated language module (1.1).** |
| `packages/ui` | — | **Keep.** One component, one consumer. Fix the class-merge footgun only (3.2). |
| `apps/desktop` | Webview shell | **Change (3.3).** Delete the dead Vite SPA or wire it; today it is neither. |

---

## Phase 0 — Correctness (before the next deploy)

These are defects that misbehave in production specifically. All six are small,
local diffs.

### 0.1 — SSE progress dies behind nginx — done

**Closes:** HIGH. Real-time progress is broken in every production deployment.
**Files:** `infra/nginx.conf`

`infra/nginx.conf:29-37` proxies every route with default buffering. The progress
endpoint (`services/api/progress.py`, `GET /documents/{id}/progress`) is an
`text/event-stream` response that never ends. nginx's default
`proxy_buffering on` accumulates the stream, and `proxy_read_timeout` defaults to
60s — so in prod the frontend's `EventSource` either receives nothing until the
buffer flushes or is disconnected mid-translation. The API already sets
`X-Accel-Buffering: no`, which nginx honours, but only for buffering; the timeout
and HTTP/1.1 keepalive still bite.

Dev never sees this: `docker-compose.yml` publishes the API directly on 8000 with
no proxy in front, so the entire SSE path is untested against the only topology
that actually serves users.

```nginx
location ~ ^/documents/[^/]+/progress$ {
    limit_req zone=api burst=20 nodelay;

    proxy_pass http://api;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 3600s;
    # ...same X-Forwarded-* headers as location /
}
```

**Trap:** do **not** add an `add_header` line inside this new location. nginx does
not inherit `http`-level `add_header` into any block that declares its own, so
the five security headers set at `nginx.conf:13-17` would silently vanish for
this route.

**Check:** with the prod compose stack up, `curl -N http://localhost/documents/<id>/progress`
must emit the `connected` event immediately rather than hanging. An automated
version belongs in a smoke test, not the unit suite.

### 0.2 — Rate limiting collapses to a single global bucket in production — done

**Closes:** HIGH. A 120 req/min per-IP limit becomes 120 req/min for the entire
deployment.
**Files:** `services/api/middleware.py`, `services/api/config.py`

`middleware.py:52` keys the limiter on `request.client.host`. In prod
(`docker-compose.prod.yml`) nothing reaches the API except through nginx, so that
value is the nginx container's IP for **every** request from **every** user. All
traffic shares one 120/min bucket; the 121st request in a minute — from anyone —
gets a 429. Two concurrent users reviewing segments can trip it.

The obvious fix is the one the code explicitly forbids. `middleware.py:45-51`
documents that keying on `X-Forwarded-For` was a verified bypass (20/20 requests
passed a limit of 5 with a rotating header). That decision is correct and must not
be silently reverted — the header is attacker-controlled *when there is no
trusted proxy*. The real bug is that the code has no notion of a trusted proxy at
all, so it must choose between "spoofable" and "useless".

Introduce that notion, as a pure function so it is testable without a server:

```python
# services/api/client_identity.py
def resolve_client_ip(peer: str | None, forwarded_for: str | None,
                      trusted_proxies: frozenset[str]) -> str:
    """Rightmost address not contributed by a trusted proxy."""
    if not peer:
        return "unknown"
    if peer not in trusted_proxies or not forwarded_for:
        return peer
    hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
    for hop in reversed(hops):
        if hop not in trusted_proxies:
            return hop
    return peer
```

Add `trusted_proxies: str = ""` to `Settings` (comma-separated, empty by
default). Empty default means behaviour is **unchanged** for anyone not opting
in, so this cannot regress a direct-exposure deployment. Set it in
`docker-compose.prod.yml` to the nginx service address.

Keep the existing `except Exception: allow` fail-open — availability over
enforcement is the right call for a limiter, and nginx's own `limit_req`
(`nginx.conf:10,30`) is the backstop.

**Check:** `services/api/tests/test_rate_limit_middleware.py` — extend the
existing `X-Forwarded-For` bypass test: with `trusted_proxies` empty, a rotating
header still must not bypass (the current regression test, unchanged); with the
peer listed as trusted, two distinct forwarded clients must get independent
buckets.

### 0.3 — Uploads are written to disk before they are validated — done

**Closes:** HIGH. Unauthenticated-adjacent disk exhaustion.
**Files:** `services/api/routers/documents.py:116-135`

The handler copies the whole upload to disk (`:117-118`), *then* checks size
(`:124-127`) and content type (`:129-135`), deleting the file if either fails.
There is no streaming cap, so the real limit is free disk — a caller holding one
project key can write arbitrarily large files, and nginx's `client_max_body_size
100M` only helps in prod.

Validate while writing:

```python
first_chunk = b""
written = 0
with open(file_path, "wb") as buffer:
    while chunk := await file.read(1024 * 1024):
        if not first_chunk:
            first_chunk = chunk[:2048]
        written += len(chunk)
        if written > max_upload_bytes:
            buffer.close(); os.remove(file_path)
            raise HTTPException(413, "File too large")
        buffer.write(chunk)
```

Sniff from `first_chunk` with `magic.from_buffer(...)` rather than re-reading the
file from disk, and reject before the row is created.

While here, close the neighbouring inconsistency: `MAX_UPLOAD_SIZE` is hardcoded
at `documents.py:50` while `settings.max_upload_size_mb` exists, is documented in
`.env.example`, and is ignored. Three places now claim to own this number
(constant, setting, nginx). Make the setting authoritative in Python and note in
`nginx.conf` that its `client_max_body_size` must not be lower.

Also drop `"application/octet-stream"` from `ALLOWED_MIME_TYPES`
(`documents.py:48`) or gate it to `.pdf` only. As written it accepts anything
libmagic cannot identify, which is most of what an attacker would send, defeating
the point of sniffing.

**Check:** `services/api/tests/` — post a body larger than the cap with a stub
`settings.max_upload_size_mb = 1`; assert 413 **and** that no file remains under
`storage_path`. Today the assertion on leftover bytes is the one that fails.

### 0.4 — Rate-limit rejections carry no CORS or security headers — done

**Closes:** MEDIUM. Browser clients cannot read their own 429.
**Files:** `services/api/main.py:51-62`

Starlette applies `add_middleware` in reverse registration order. Registration is
CORS (`:51`), `SecurityHeaders` (`:60`), `RequestLogging` (`:61`), `RateLimit`
(`:62`), so the runtime chain outermost-first is **RateLimit → RequestLogging →
SecurityHeaders → CORS**. `RateLimitMiddleware` returns its `JSONResponse`
(`middleware.py:67-70`) without calling downstream, so a 429 never passes through
either CORS or the security headers. The browser sees an opaque CORS failure, not
a rate-limit message, and the frontend cannot distinguish it from an outage.

Register CORS **last** so it ends up outermost:

```python
app.add_middleware(RateLimitMiddleware, requests_per_minute=120)
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(CORSMiddleware, ...)   # last = outermost
```

Note the reordering also means `RequestLoggingMiddleware` no longer logs
rate-limited requests (they short-circuit above it). That is a real trade-off;
if those need logging, log them inside the limiter where the decision is made.

While here: `requests_per_minute=120` is hardcoded at `main.py:62` while every
other operational knob is a setting. Promote it to `Settings` for parity with
`nginx.conf:10`, which states the same number independently.

**Check:** a test asserting a 429 response carries `X-Content-Type-Options` and,
for a request with an `Origin` header, `Access-Control-Allow-Origin`. Fails today.

### 0.5 — `/ready` leaks internal exception text — done

**Closes:** MEDIUM. Unauthenticated information disclosure.
**Files:** `services/api/main.py:83-96`

Both probes interpolate the raw exception into the response body
(`detail=f"Database unavailable: {exc}"`). SQLAlchemy and asyncpg connection
errors routinely embed the DSN — host, port, database, sometimes user. `/ready`
is unauthenticated by design.

Log the exception, return a fixed string:

```python
except Exception:
    logger.exception("Readiness probe failed: database")
    raise HTTPException(503, detail="Database unavailable")
```

**Check:** `test_main.py` already asserts `"Database unavailable"` is in the
detail; tighten it to assert equality, so a future `{exc}` reintroduction fails.

### 0.6 — Production compose cannot start from `.env.example` — done

**Closes:** MEDIUM. Documented setup path produces a silently broken deployment.
**Files:** `.env.example`, `docs/plans/getting-started.md`

`docker-compose.prod.yml` requires `POSTGRES_PASSWORD` with no default
(`:6,31-32,61-62`) and uses `POSTGRES_USER`/`POSTGRES_DB` with defaults.
`.env.example` contains **zero** `POSTGRES_*` entries (verified: `grep -c` = 0).
An operator following the documented path gets `DATABASE_URL=postgresql+asyncpg://transly:@postgres:5432/transly`
— an empty password — which fails at connect time with an authentication error
that names none of this. `getting-started.md` already lists `POSTGRES_PASSWORD`
as required, so the docs and the template disagree.

Add the three variables to `.env.example` with a comment that they are consumed
by the prod compose file only, and add the `docker compose … config` pre-flight
check to `getting-started.md`.

**Check:** `docker compose -f infra/docker-compose.prod.yml config` against a
`.env` copied verbatim from `.env.example` must not produce a URL containing
`:@`.

---

## Phase 1 — Contract integrity

This is the inconsistency class. Each item is one fact stored twice with an
incomplete guard. The fix in every case is to make the guard total or remove the
duplication — never a one-time manual reconciliation, which regresses on the next
edit.

### 1.1 — Generate the language constants instead of mirroring them — done

**Closes:** The root cause of the adding-a-language checklist.
**Files:** `services/shared/constants.py`, `packages/shared/src/types/`, CI

Today the same 26-language dataset is hand-written in Python and TypeScript.
Only **one** of the four mirrored structures is enforced. Verified consumer
analysis:

| Structure | Python consumer | TS consumer | Guarded? |
|---|---|---|---|
| `SUPPORTED_LANGUAGES` | validators, classifier | project form | Yes |
| `LANGUAGE_LABELS` | **none but the test itself** | `projects/new/page.tsx:46` | Partially |
| `RTL_LANGUAGES` | **none** | `segment-editor.tsx:50-51` | No |
| `LANGUAGE_NAMES` | **none — zero consumers repo-wide** | — | No |

Two of these are pure ceremony: `LANGUAGE_NAMES` has no reader anywhere, and
Python's `LANGUAGE_LABELS` exists only so a test can assert it covers
`SUPPORTED_LANGUAGES`. That is a test validating a structure that exists for the
test.

This is pure data mirrored across a language boundary, which is precisely what
codegen is for. Emit the data half from Python:

```
services/shared/constants.py          # authoritative
scripts/generate_language_ts.py       # emits the file below
packages/shared/src/types/languages.generated.ts   # checked in, header says DO NOT EDIT
```

`project.ts` imports `SUPPORTED_LANGUAGES`, `LANGUAGE_LABELS`, and
`RTL_LANGUAGES` from the generated module and keeps every hand-written thing
(zod schemas, `projectFieldsSchema`, the refinements) exactly where it is. CI
runs the generator and fails if `git diff --exit-code` is dirty — the standard
generated-artifact drift check, one script and one CI step.

This deletes steps 1 and 3 of the "Adding a language" checklist outright, and
retires the regex-scraping test in `test_single_source_of_truth.py:135-158`,
whose `r'"(\w+)"'` extraction would silently fail on the first hyphenated code
anyway (`zh-Hant` is explicitly anticipated in both files' comments and would not
match `\w+`).

Also fix the TS typing while touching it: `RTL_LANGUAGES` is
`readonly string[]` (`project.ts:69`), so a typo'd code compiles fine. The
generated form should be `readonly SupportedLanguage[]`.

Delete `LANGUAGE_NAMES` and Python-side `RTL_LANGUAGES` as part of this item;
keep Python `LANGUAGE_LABELS` only because the generator reads it.

**Check:** add a language to `constants.py` only, run CI: the drift check fails
until the generator is re-run. Then the full suite passes with no TS edit.

### 1.2 — Enforce parity for all three status enums, and fix the live drift — done

**Closes:** Live, undetected `ProjectStatus` divergence.
**Files:** `services/shared/schemas.py:18-32`, `packages/shared/src/types/project.ts:71-86`

Only `SegmentStatus` is parity-tested. The unguarded pair has already drifted:

```python
class ProjectStatus(str, Enum):
    DRAFT = "draft"; ACTIVE = "active"; COMPLETED = "archived"   # 3 values
```
```ts
projectStatusSchema = z.enum(["draft","active","completed","archived"])  // 4 values
```

The TS union accepts `"completed"`, which the backend can never emit, and the
Python member name `COMPLETED` maps to the value `"archived"` — a name/value
disagreement that will mislead every reader. `DocumentStatus` happens to match
today but is equally unguarded.

Two steps, in order:

1. **Decide the vocabulary before editing.** Audit live rows
   (`SELECT DISTINCT status FROM projects`) — if any row holds `"completed"`, a
   data migration is required and this stops being a one-line change. If not
   (expected: only `"draft"`), remove `"completed"` from the TS enum and rename
   the Python member to `ARCHIVED = "archived"`.
2. **Generalize the existing test.** `test_segment_status_enum_matches_the_ts_schema`
   is already the right idiom; parametrize it over
   `(ProjectStatus, "projectStatusSchema")`, `(DocumentStatus, "documentStatusSchema")`,
   `(SegmentStatus, "segmentStatusSchema")` so the next enum cannot drift.

**Check:** the parametrized test fails on `projectStatusSchema` before step 1 and
passes after.

### 1.3 — Close the model-id scanner's vendor hole — done

**Closes:** The single-source-of-truth guard has a blind spot it did not have
when it was written.
**Files:** `services/worker/tests/test_single_source_of_truth.py:19-22`

The scanner matches a hardcoded vendor alternation:

```python
r"""["'](?:openai|anthropic|google|qwen|deepseek|cohere|voyageai|nvidia|"""
r"""meta-llama|mistralai)/[a-zA-Z0-9._:-]+["']"""
```

`MODEL_PRICING` now contains `tencent/hy-mt2-1.8b` and `tencent/hy-mt2-30b-a3b`,
and the eval notes reference `x-ai/…`. Neither vendor is in the alternation, so a
`"tencent/hy-mt2-30b-a3b"` literal hardcoded into `gateway.py` today would pass
CI — exactly the failure mode the test exists to prevent, and it degrades further
with every vendor added.

Derive the vendor set from the registry instead of restating it:

```python
from services.shared.models import MODEL_PRICING
VENDORS = sorted({m.split("/")[0] for m in MODEL_PRICING if "/" in m})
MODEL_ID = re.compile(rf"""["'](?:{"|".join(map(re.escape, VENDORS))})/[\w.:-]+["']""")
```

Now registering a model automatically extends the guard that protects it.

**Check:** temporarily paste `"tencent/hy-mt2-1.8b"` into a non-registry module;
the test must fail. It passes today.

### 1.4 — Enforce the embedding dimension against the ORM column — done

**Closes:** Silent, unrecoverable corruption risk.
**Files:** `services/shared/models_db.py`, `services/shared/models.py`

`TranslationMemoryEntry.embedding` is `Vector(1536)`, hard-coupled to
`EMBEDDING_MODEL = "openai/text-embedding-3-small"`. Nothing connects the two.
Changing the embedding model to one with a different dimension yields insert
errors at best; changing to another 1536-dim model silently mixes incompatible
vector spaces in one table, which no test would catch and which poisons every
subsequent TM search.

Name the coupling and assert it:

```python
# services/shared/models.py
EMBEDDING_DIMENSIONS = 1536   # must match Vector(...) in models_db.py
```

Use it in the column definition, and add a test asserting the ORM column's
dimension equals the constant. Add a comment on `EMBEDDING_MODEL` stating that
changing it requires a migration **and** a re-embed of existing rows, not just a
constant edit.

**Check:** a test reading `TranslationMemoryEntry.__table__.c.embedding.type.dim`
against `EMBEDDING_DIMENSIONS`.

### 1.5 — Remove the `metadata` / `metadata_` landmine from the shared schema — done

**Closes:** Latent, high-blast-radius bug.
**Files:** `services/shared/schemas.py:88-98`

`Segment` declares a field named `metadata` with `from_attributes=True`, while
the ORM attribute is `metadata_` (the column is named `metadata`; `models_db.py`
maps it aside precisely because `Base.metadata` is SQLAlchemy's own registry).
Calling `Segment.model_validate(orm_segment)` would resolve `metadata` to the
`MetaData` object and either raise or serialize the schema registry.

This is inert only because nothing imports this model — the API defines its own
`SegmentResponse` in `routers/segments.py`. That makes it a trap primed for the
next person who reaches for the obvious shared schema.

Either delete the unused `Segment` model, or fix it properly:

```python
metadata_: dict[str, Any] | None = Field(default=None, alias="metadata")
model_config = ConfigDict(from_attributes=True, populate_by_name=True)
```

Recommendation: **delete it.** An unused schema that disagrees with the ORM is
worse than no schema, and `SegmentResponse` already covers the real need.

**Check:** if kept, a test doing `Segment.model_validate(orm_segment)` and
asserting the JSON payload round-trips. If deleted, the suite is unchanged.

---

## Phase 2 — Boundaries & cohesion

### 2.1 — Remove the last inverted dependency in the shared kernel — done

**Closes:** The kernel's own docstring describes an invariant it violates.
**Files:** `services/shared/db.py:15`, `services/api/config.py`

`services/shared/db.py` opens by explaining that Base and the engines live in the
kernel so the worker no longer imports `services.api` internals — then imports
`from services.api.config import settings` on line 15. The direction was not
removed, only narrowed to one edge.

Consequences today: importing *anything* from `services.shared` constructs the
full API `Settings` object and both SQLAlchemy engines at import time. That is
why worker tests and Alembic both need a valid 32-char `SECRET_KEY` to import a
module that has nothing to do with secrets, and why the test suite must be run as
`SECRET_KEY=… python -m pytest`.

Move `Settings` into the kernel where its dependents already live:

```
services/shared/config.py     # Settings + the singleton
services/api/config.py        # from services.shared.config import Settings, settings  (re-export)
```

The re-export keeps every existing `from services.api.config import settings`
import working, so this is mechanical and behaviour-preserving. `services/shared`
then depends on nothing outside itself, matching the rule stated in
`transly-optimization-plan.md`.

Do it as one commit, alone.

**Check:** `python -c "import services.shared.constants"` in a clean env with no
`.env` present must not raise. Full suite unchanged otherwise.

### 2.2 — Narrow the API → worker dependency to a string — dispatch half done

**Closes:** MEDIUM. The API image imports worker internals.
**Files:** `services/api/routers/documents.py:19-20`

The router imports `services.worker.celery_app` and
`services.worker.exporters.docx_exporter.DocxExporter`. The previous plan
anticipated exactly this residue ("can be narrowed to a string task name if
desired") — it is now the only remaining coupling and it forces the API image to
carry the worker's parser/exporter dependency tree.

Two halves:

- **Task dispatch:** replace the imported app with a thin `celery.Celery` client
  configured from `settings.celery_broker_url`, invoked by task name. The names
  are already strings at the call sites.
- **Export:** `DocxExporter` is worker code executed synchronously inside the
  API (`_export_docx_sync`, `:29-31`). The cleaner boundary is an export **task**
  the API enqueues, with the file served on a subsequent request. That is a
  behaviour change (export becomes async, the frontend polls or waits), so it is
  a bigger diff than the rest of this plan.

Recommendation: do the dispatch half now; treat the export half as a separate,
explicitly scoped change. Note that `apps/web/app/projects/view/project-detail.tsx`
currently downloads the export from the same request, so the UI change is real
work, not incidental.

**Check:** `pip install -r services/api/requirements.txt` without the worker's
parser dependencies still boots the API. (Also removes `python-docx`/`pymupdf`
from the API's runtime surface — see 3.5.)

### 2.3 — A query-key factory for the web app — done

**Closes:** A live cache bug plus the class it belongs to.
**Files:** `apps/web/lib/`, `apps/web/app/components/upload-form.tsx:19`

`upload-form.tsx:19` invalidates `["project", projectId]` after a successful
upload, but the document list is cached under `["documents", id]`
(`project-detail.tsx:34`). **Verified:** the two do not match, so a freshly
uploaded document does not appear until an unrelated refetch or an SSE event
happens to refresh it. Users experience this as "the upload didn't work".

String-literal keys spread across components have no compile-time relationship.
Introduce the standard React Query key factory:

```ts
// apps/web/lib/queryKeys.ts
export const qk = {
  project:   (id: string) => ["project", id] as const,
  documents: (id: string) => ["documents", id] as const,
  segments:  (documentId: string) => ["segments", documentId] as const,
  glossary:  (id: string) => ["glossary", id] as const,
  dashboard: (id: string) => ["dashboard", id] as const,
};
```

Replace every literal with a factory call, and fix the upload mutation to
invalidate `qk.documents(projectId)`.

**Check:** upload a document with the network tab open — the document list
refetches immediately. A React Testing Library test asserting the mutation's
`onSuccess` invalidates the documents key is the durable version.

### 2.4 — Name the project-discovery gap — short term done

**Closes:** Documents an architectural constraint that currently reads as a bug.
**Files:** `apps/web/lib/api.ts`, `apps/web/lib/auth.ts`

`getProjects()` does not call `GET /projects` (admin-gated by design); it fans
out `getProject(id)` over ids scraped from `localStorage`. So the project list is
per-browser: clearing site data, switching machines, or opening the app in a
private window shows **no projects even though the API has them**, and there is
no in-app path to recover the list.

This follows necessarily from the auth model (no accounts, keys derived per
project) and is not fixable inside the frontend. It deserves an explicit decision
rather than surprise:

- **Short term:** surface it in the UI. An empty project list should say "projects
  are remembered per browser — paste a project link or ID to add it here", with an
  input that calls `ensureProjectKeyCached`. Cheap, honest, unblocks the user.
- **Long term:** it is the same root cause as the public `GET /projects/{id}`
  key-recovery gap, and both dissolve if accounts are ever introduced. Do not
  solve it halfway.

**Check:** none automatable; this is a product decision to record.

### 2.5 — Fix the dashboard's terminology N+1 — done

**Closes:** MEDIUM. Endpoint cost grows with glossary × corpus size.
**Files:** `services/api/routers/dashboard.py`

Terminology variance issues one `ILIKE '%term%'` query per glossary entry, each an
unindexed sequential scan over the project's `segments.source_text`. On the
project's own stated design target (a 2,000-segment book) with a 50-term
glossary, that is 50 full scans per dashboard load.

Keep the CQRS read-model shape — the fix is the query, not the layering:

- Fetch the project's segments once (`source_text`, `target_text`) and do the
  term matching in Python, or
- Add a trigram index (`pg_trgm`, `CREATE INDEX … USING gin (source_text gin_trgm_ops)`)
  and keep the per-term queries.

Prefer the single-fetch version: it needs no extension, no migration, and the
result set is already bounded by one project.

Also add the missing index on `segment_feedback.project_id` (the dashboard groups
on it, and `001_initial_schema.py` indexes the equivalent column on every other
child table).

**Check:** count queries with SQLAlchemy's event hooks in a test — assert the
dashboard issues a constant number regardless of glossary size.

---

## Phase 3 — Hygiene

Individually minor; collectively they are what makes the repo read as
inconsistent. Batch them, do not spread them across PRs.

### 3.1 — Delete dead code — done

All verified as having zero consumers repo-wide:

| Symbol | File | Note |
|---|---|---|
| `TranslationDirection` | `services/shared/schemas.py:13-15` | `EL_TO_EN`/`EN_TO_EL` — a two-language vestige that now contradicts 26 supported languages. |
| `LANGUAGE_NAMES` | `services/shared/constants.py:72` | Zero readers. Removed by 1.1. |
| `RTL_LANGUAGES` (Python) | `services/shared/constants.py:66` | Zero readers. Removed by 1.1. |
| `access_token_expire_minutes`, `algorithm` | `services/api/config.py:42` | No JWT flow exists. |
| `Segment` schema | `services/shared/schemas.py:88-98` | See 1.5. |

Each deletion is safe only because the grep was exhaustive; re-run it at the time
of the change rather than trusting this table.

### 3.2 — `packages/ui` class merging — done (documented)

`Button` concatenates `className` onto its variant classes, so `bg-green-600`
collides with the variant's `bg-blue-600` and the winner is decided by CSS source
order, not by the prop. Either add `tailwind-merge` (one small dependency,
correct semantics) or document that `className` cannot override variant colors
and add variants instead. Given one component and one consumer, documenting is
defensible; adding the dependency is better if the component library grows.

### 3.3 — Resolve the desktop app's split identity — done

`apps/desktop` contains two entry points that disagree, verified in the skill
pass: Tauri serves `apps/web/dist` directly, while a separate Vite SPA
(`src/App.tsx`) iframes `localhost:3000` and is referenced by nothing in
`tauri.conf.json`. Root `pnpm build` builds the SPA; the Tauri bundle never uses
it.

Additionally: `src/App.css` contains `@tailwind` directives with **no Tailwind or
PostCSS config in the package**, so every class in `App.tsx` is unstyled;
`bundle.icon` is an empty array despite a fully populated `icons/`; the CSP
hardcodes `http://localhost:8000`, so a packaged app cannot reach any other API
host; and the package declares `@transly/ui`, `@transly/shared`, and
`@tauri-apps/api` while importing none of them.

Decide once: **delete the Vite SPA** (recommended — the Tauri path is the
product) or wire it up properly. Then fix the icon array and make the CSP
`connect-src` build-time configurable alongside `NEXT_PUBLIC_API_URL`, which it
must already match.

### 3.4 — Close the test-coverage gaps that hide regressions — done

- **Eval datasets:** 18 `.jsonl` files exist; `test_evals_datasets.py` validates
  3 by name. Iterate the directory instead of listing filenames, inferring the
  expected schema from the suffix (`_hallucination`, `_fluency`, else quality).
- **Skipped parser tests:** two tests in `test_parsers.py` are `skipif`-gated on
  a gitignored PDF, so they never run anywhere. Either commit a small redistributable
  fixture or delete them — a test that cannot run is worse than no test, because
  it reads as coverage.
- **`pnpm test` is a no-op.** `apps/web` has no test script, so CI's `node` job
  passes its test step by testing nothing. Either add a minimal component test
  (the query-key invalidation from 2.3 is a good first one) or state plainly in
  CI that the frontend is lint-and-build-gated only.

### 3.5 — Build and packaging hygiene — done except the trivy scan

- `pytest`/`pytest-asyncio` ship in `services/api/requirements.txt` and therefore
  into the production image. Split a `requirements-dev.txt`.
- `services/worker/requirements.txt` duplicates the API's pins with a comment
  asking a human to keep them in sync. Use a shared constraints file so the
  duplication is enforced rather than requested.
- Both Dockerfiles pin base images to floating tags (`python:3.12-slim`,
  `pgvector/pgvector:pg16`). Pin digests; this is the outstanding half of
  `transly-fix-plan.md` item 5.2, along with the never-added trivy scan.
- The API Dockerfile runs `alembic upgrade head` in its `CMD`, so every replica
  races to migrate on boot. Move migrations to an init container or a deploy step.
- `package.json`'s `dev:api` starts the full dev compose stack (including the
  containerized API on 8000) and then starts a host uvicorn on **the same port**.
  Either bring up only `postgres valkey` (as every doc instructs) or drop the
  script.

### 3.6 — Correct the stale documentation — done

- `AGENTS.md` states five supported languages; there are 26. It also predates the
  shared kernel. Either refresh it or delete it in favour of `CLAUDE.md`, which is
  current — two agent-facing files that disagree is worse than one.
- `services/shared/constants.py`'s `MAX_TRANSLATION_WORKERS` comment points at
  `services/api/database.py`, which no longer exists (the pool moved to
  `services/shared/db.py`). The numbers it quotes are still correct.
- `README.md` claims `MAX_TRANSLATION_WORKERS = 12` while `CLAUDE.md` says 3.
  `constants.py` says 12; fix `CLAUDE.md`.

---

## Deliberately not doing

Each considered and rejected, with the trigger that would change the answer.

**Hardening `GET /projects/{id}`.** Still a deliberate key-recovery mechanism,
still documented, still a product decision rather than a bug. 2.4 makes its
downstream consequence visible in the UI without changing the endpoint.
→ **Trigger:** multi-tenant use, or project UUIDs reaching untrusted parties. The
fix then is an out-of-band recovery flow, not patching the endpoint.

**A provider `Protocol` over DeepL/OpenRouter.** Unchanged from the previous
plan: two providers, no third planned.
→ **Trigger:** a third provider.

**Making the rate limiter fail closed.** Tempting alongside 0.2, but a limiter
that rejects traffic when its own datastore is unreachable converts a Valkey
blip into a full outage. nginx's `limit_req` is the independent backstop.
→ **Trigger:** evidence of abuse exploiting a Valkey outage.

**An internal API between worker and API.** Unchanged: both processes deploy
together, one team. 2.1 and 2.2 capture the maintainability win.
→ **Trigger:** independent scaling, or a second team owning one side.

**Rewriting the SSE transport (WebSockets, long-poll).** 0.1 is a six-line nginx
fix. Replacing the transport is a large change to solve a configuration problem.
→ **Trigger:** a deployment target that cannot be configured to stream, or a need
for bidirectional messaging.

**Generating the status enums (extending 1.1 to Phase 1.2).** Statuses carry
semantics and change rarely; a generated enum reads worse than a written one and
the parity test is sufficient. The language lists are different — they are pure
data and change often.
→ **Trigger:** a third consumer of the status vocabulary.

**Splitting `dashboard.py` into a service layer.** Still a legitimate CQRS read
model. 2.5 fixes the query cost without moving the code.
→ **Trigger:** a second consumer needing the same projections.

---

## Sequencing and risk

```
Phase 0 (deploy-blocking)   Phase 1 (contracts)      Phase 2 (boundaries)    Phase 3 (hygiene)
0.1 nginx SSE               1.1 generate languages   2.1 kernel config       3.1 dead code
0.2 trusted proxy           1.2 status parity        2.2 narrow API→worker   3.2 ui merge
0.3 upload streaming        1.3 scanner vendors      2.3 query-key factory   3.3 desktop
0.4 middleware order        1.4 embedding dims       2.4 discovery gap       3.4 test gaps
0.5 /ready leak             1.5 metadata schema      2.5 dashboard N+1       3.5 packaging
0.6 env template                                                             3.6 docs
```

**Hard dependencies.** 1.1 must land before 3.1 (it performs two of the
deletions). 1.2's step 1 is gated on the production data audit — do not edit the
enum before running it. 2.1 should land alone, as a pure import move. Everything
else is independent.

**Risk profile.** Phase 0 is six small diffs, but 0.2 and 0.4 touch security
behaviour: 0.2 must preserve the existing `X-Forwarded-For` regression test
unchanged (the empty default guarantees this), and 0.4 changes which requests get
logged. 0.1 cannot be verified by the unit suite at all — it needs the prod
compose stack, which is exactly why it survived this long. Phase 1 is the highest
value and lowest risk: mechanical, fully test-covered, and it removes future work
rather than adding it. Phase 2's 2.2 is the only item with a genuine behaviour
change, and its export half is explicitly deferred. Phase 3 is safe but should be
batched, not dripped.

**One rule across all phases:** no item changes translation output, routing
tiers, or prompt text. The eval-scored model routing table is the product's
memory of expensive measurements — if a diff here moves a quality metric,
revert it and find out why.

---

## Note on CI

Every check named in this plan currently reports failure for a reason unrelated
to the code: GitHub Actions is not assigning runners to this repository. Both the
`python` and `node` jobs complete in ~2 seconds with empty output and no
downloadable logs, on the base branch as well as on PRs. Nothing in this plan can
be validated in CI until that is resolved at the repository/organization level
(Settings → Actions → General, and Actions minutes/billing). Until then, treat
local `python -m pytest services/api/tests services/worker/tests -v` as the gate.
