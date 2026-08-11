# Architecture Remediation Plan

Derived from the ARCH-AUDIT-V2 pass (2026-08-10) plus a follow-up read of the
live code. Score at time of writing: 6/10, maturity "Early Production".

Ordering principle: **correctness before cohesion, cohesion before boundaries.**
A race that corrupts routing state costs more than a 525-line file does. Every
item below names the finding it closes, the paradigm chosen for that module and
why, the shape of the diff, and the one check that fails if the change is wrong.

Two items in Phase 0 (0.5, 0.6) were **not** in the audit — they surfaced while
reading the code for this plan. Both block the API event loop on network I/O.

---

## Paradigm decisions per module

The audit asked "optimal patterns per module". Most of this codebase already
picked well. The table records what stays as much as what changes, because
"leave it alone" is the cheapest correct answer and needs stating explicitly so
nobody refactors it later out of tidiness.

| Module | Paradigm | Decision |
|---|---|---|
| `worker/parsers/` | Strategy + Factory | **Keep as-is.** `DocumentParser` ABC + `ParserFactory._parsers` list is textbook and already correct. |
| `worker/agents/` | Chain of independent handlers, fail-soft | **Keep as-is.** Per-agent `try/except` → `severity="info"` flag is the right isolation. |
| `worker/router/` | Strategy (decide) / Facade (execute) | **Keep the split.** Classifier decides, gateway executes. Provider `Protocol` **deferred** — see "Not doing". |
| `worker/router/escalation.py` | Structural typing (`Protocol`) | **Keep.** Already the in-repo precedent for provider abstraction when it's needed. |
| `worker/tasks/translate_document.py` | Staged pipeline, plain functions | **Split into named steps.** No class hierarchy, no injectable stage registry — procedural is correct for a linear pipeline. |
| Segment status | State machine, single derivation function | **Centralize.** One pure `_status_for(flags)`, called from both writers. |
| `CircuitBreaker` / `ModelHealth` | Guarded mutable state | **Add locks.** Matches `TranslationMemo`'s existing `threading.Lock` idiom (translate_document.py:47). |
| `api/routers/dashboard.py` | CQRS read model | **Keep inline queries.** A read-only analytics router owning its own projections is a legitimate pattern, not a layer leak. Moving 6 joins into `crud.py` buys nothing. |
| `api/routers/*` (write paths) | Layered (router → crud → models) | **Fix the two escape hatches** that open sync sessions inline. |
| `api` ↔ `worker` | Shared kernel | **Move ORM models to `services/shared/`.** Not an internal API — see "Not doing". |
| `apps/web` | Server-state via React Query | **Keep.** Extract one duplicated hook, nothing more. |
| `packages/shared` | Shared kernel / DTO contracts | **Extend** with the 5 missing response types. |
| `packages/ui` | — | **Leave.** One component, one consumer. Delete the unused desktop dependency line only. |

---

## Phase 0 — Correctness (before next feature)

Small diffs, real defects. All six fit in one sitting.

### 0.1 — Lock the circuit breaker and model-health state

**Closes:** HIGH, unsynchronized shared state across 12 threads.
**Files:** `services/worker/router/gateway.py`

`TranslationGateway` is built once per document (translate_document.py:63) and
handed to every pool thread (:140). Its two `CircuitBreaker` instances (:117-118)
and `_model_health` dict (:121) are mutated concurrently with no lock.

Note `can_execute()` **also mutates** (`self.state` at :99 and :103) — it is not
a read-only predicate, so guarding only `record_*` would miss half the race.

`_health()` (:123-126) does check-then-insert on a dict: two threads can both
miss, both construct a `ModelHealth`, and one thread's outcomes are then written
to an object that gets discarded.

```python
class CircuitBreaker:
    def __init__(self, failure_threshold: int = 3, recovery_timeout: float = 60.0):
        ...
        self._lock = threading.Lock()

    def record_success(self) -> None:
        with self._lock:
            self.failures = 0
            self.state = "closed"

    # record_failure and can_execute likewise wrapped whole
```

For the gateway, one lock covering both the dict lookup and the `record()` call:

```python
def _record_health(self, model: str, success: bool) -> None:
    with self._health_lock:
        self._model_health.setdefault(model, ModelHealth()).record(success)
```

`order_models_by_health` reads the dict without the lock — a torn read there
only misorders one attempt, which the fallback loop already tolerates. Not worth
holding a lock across the sort.

**Check:** `services/worker/tests/test_gateway.py` — spawn 20 threads hammering
`record_failure()` on one breaker, assert `failures == 20`. Fails today.

### 0.2 — Give a segment a `failed` status

**Closes:** HIGH, silent partial failure.
**Files:** `services/worker/tasks/translate_document.py`, `apps/web` (badge only)

When every provider fails for one segment, the exception propagates out of the
future, gets logged at :152-157, and the row **stays `pending` forever**. The
document still reports `reviewing`. There is no query that finds these.

Important subtlety: the re-run query filters `Segment.status == "pending"`
(:102). Marking a segment `failed` would therefore *remove* the free retry it
currently gets on the next run. So do both halves:

```python
# in the except at :152
_mark_segment_failed(segment_id, str(exc))   # status="failed", reason in metadata_

# and widen the pickup filter at :102
.filter(Segment.status.in_(("pending", "failed")))
```

Now failure is queryable *and* still retried on re-run. Add a neutral badge in
`segment-editor.tsx` so a failed row is visible rather than blank.

**Check:** `services/worker/tests/` — stub a gateway that always raises, run one
segment, assert `status == "failed"` and the reason lands in `metadata_`.

### 0.3 — Single source for the Valkey URL

**Closes:** MEDIUM, config drift.
**Files:** `services/api/middleware.py:38`, `services/api/progress.py:27`

Both call `os.getenv("VALKEY_URL", "redis://localhost:6379/0")` directly,
bypassing `Settings`. Anything set only in `.env` via `settings.valkey_url`
(config.py:31) is silently ignored by the rate limiter and the progress bus.

```python
from services.api.config import settings
valkey.from_url(settings.valkey_url)
```

Two lines. `progress.py` is imported by the worker, so confirm no import cycle
appears — `config` imports nothing from `progress`, so it is clean.

**Check:** `services/api/tests/test_config.py` — monkeypatch `settings.valkey_url`,
assert the client is built from it.

### 0.4 — Make CI actually gate the frontend

**Closes:** MEDIUM, no frontend enforcement.
**Files:** `.github/workflows/ci.yml`

The `node` job runs `pnpm install` (:100) and `pnpm build` (:103) and stops.
`pnpm lint` and `pnpm test` exist as Turbo pipelines and are never invoked, so
every frontend regression ships past CI.

```yaml
      - name: Lint
        run: pnpm lint

      - name: Test
        run: pnpm test
```

Expect this to go red on first run — that is the point. Fix what it finds in the
same PR or quarantine explicitly, do not merge it green by weakening the step.

**Check:** the CI run itself.

### 0.5 — Stop blocking the event loop on export *(not in the audit)*

**Closes:** New. `export_document` is `async def` (documents.py:193) and calls a
fully synchronous `DocxExporter(session).export(...)` at :211-213. For a
book-sized document this stalls **the entire API event loop** — every other
request, including all open SSE progress streams — for the duration of the
export.

`asyncio.to_thread` is already the in-repo idiom for exactly this (progress.py:70).

```python
await asyncio.to_thread(_export_docx_sync, document_id, output_path)
```

where `_export_docx_sync` opens its own `SyncSessionLocal` and runs the exporter.
This also removes one of the two router→worker sync-session escape hatches.

**Check:** existing export test still passes; optionally assert the handler
returns while a slow stub exporter is still running.

### 0.6 — Stop blocking the event loop on TM writes *(not in the audit)*

**Closes:** New, same class as 0.5 and worse in frequency.
`update_segment` (segments.py:140-152) opens a sync session and calls
`tm.add(...)` inline in an async handler. `TranslationMemory.add` makes an
**embedding API call** — a network round trip — so every single segment approval
blocks the whole API event loop until OpenRouter responds.

Same fix:

```python
await asyncio.to_thread(_add_to_tm_sync, ...)
```

Keep the existing `except Exception: logger.exception(...)` — a TM write failing
must not fail the approval. That part is already right.

**Check:** approval endpoint test with a stub TM that sleeps; assert response
latency is not gated on it.

---

## Phase 1 — Cohesion (next sprint)

### 1.1 — One status-derivation function

**Closes:** MEDIUM, duplicated state logic.
**Files:** `services/worker/tasks/translate_document.py`

`_finish_segment` (:489-525) already exists and its docstring already claims to
be the shared writer. `_judge_pending_segments` (:467-481) then reimplements
both the `qa_flags` dict (:469-476 vs :509-516) and the status rule
(:477-481 vs :522-525) independently. The centralization is half-done.

```python
def _status_for(flags: list[QAFlag]) -> str:
    return "qa_flagged" if any(f.severity in ("error", "warning") for f in flags) else "translated"

def _qa_flags_payload(flags: list[QAFlag]) -> dict:
    ...
```

Call both from each site. ~15 lines net deleted.

While here: document the deliberate asymmetry with `escalation.py:25`, where
`EscalateOnQaError` fires on `error` **only**, while status flips on
`error | warning`. That is defensible (escalation is expensive, flagging is
free) but currently undocumented, so it reads as a bug to the next reader.

**Check:** parametrized test over flag combinations asserting both writers agree.

### 1.2 — Split the 177-line `_translate_segment`

**Closes:** HIGH, god-function.
**Files:** `services/worker/tasks/translate_document.py`

Keep it procedural — a linear pipeline does not want a class hierarchy. Three
extractions, following the seams the code already has:

- `_try_shortcut(segment, memo) -> bool` — the no-letters (:267-278) and memo-hit
  (:283-295) early exits.
- `_plan_segment(...) -> SegmentPlan` — TM search, distance, classify, rerank
  (:300-326). `SegmentPlan` as a frozen dataclass.
- `_execute_and_persist(...)` — the closures, escalation call, `_finish_segment`
  (:331-405).

`_translate_segment` drops to ~40 lines of orchestration. The `run_translate` /
`run_qa` closures stay closures — they capture `timings` and `segment`, and
hoisting them to methods would mean threading that state through by hand for no
gain.

**Check:** the existing worker suite must pass unchanged. This is a pure
refactor; if a test needs editing, the refactor changed behavior.

### 1.3 — Hoist job fields off the detached ORM object

**Closes:** Latent fragility found while reading.
**Files:** `services/worker/tasks/translate_document.py:66-124`

`SyncSessionLocal` is built **without** `expire_on_commit=False`
(database.py:36-40), so the default `True` applies. `project` is read at
:136-137 and :180-181 — after its session closed at :124. It works today only
because accessing `project.id` at :87 triggered a full-row refresh that left the
other columns loaded. Add one `session.commit()` late in that block and the next
access raises `DetachedInstanceError`.

Fix folds naturally into 1.2: capture primitives inside the `with` block.

```python
@dataclass(frozen=True)
class TranslationJob:
    document_id: str
    project_id: UUID
    source_language: str
    target_language: str
    glossary_terms: list[dict]
    chapter_ids: list[UUID]
```

Nothing after the block touches an ORM object. Also removes the audit's
"`pending` is overloaded" confusion at the call boundary.

**Check:** add `session.commit()` at the end of the load block — with the
dataclass it stays green, without it, it raises.

### 1.4 — Share the remaining API types

**Closes:** MEDIUM, partial type sharing.
**Files:** `packages/shared/src/types/`, `apps/web/lib/api.ts`

`DocumentResponse` (api.ts:62-70), `QaFlag`/`QaFlags` (:129-139),
`SegmentResponse` (:141-150), `ProgressEvent` (:199-205), `DashboardResponse`
(:246-268) are hand-written locally while project/glossary types come from
`@transly/shared`. Move all five across, matching the existing zod-schema style
in `project.ts`.

Do **not** add runtime validation on every response — the API is first-party and
Pydantic already validates on the way out. Types at the boundary are enough.

**Check:** `pnpm build` (now gated by 0.4).

### 1.5 — One project-key bootstrap hook

**Closes:** LOW, duplication.
**Files:** `apps/web/app/projects/view/project-detail.tsx:32-35`,
`apps/web/app/dashboard/page.tsx:21-26`

Identical "fetch project → cache `api_key`" effect in two places. Extract
`useProjectKeyBootstrap(projectId)` into `apps/web/lib/`. ~20 lines deleted.

**Check:** both pages still authenticate after a `localStorage` clear.

---

## Phase 2 — Boundaries (next quarter)

### 2.1 — Move ORM models into the shared kernel

**Closes:** CRITICAL, shared-database coupling (the tractable half).
**Files:** `services/api/models.py` → `services/shared/models_db.py`, plus imports

The worker imports `services.api.database` and `services.api.models` directly
(translate_document.py:10-11) and writes to those tables from five call sites.
The API imports worker internals back (documents.py:18-19, segments.py:17).
Neither process can be reasoned about without the other's internals.

The full fix — an internal API between them — is **not** justified yet (see
"Not doing"). The cheap, high-value half is removing the *directionality*: move
`Base`, the engines/sessionmakers, and the five ORM models into
`services/shared/`, so both processes depend on a shared kernel and neither
imports the other's internals.

This is a mechanical import rewrite with zero behavior change, fully covered by
the existing suite. Do it as one commit, alone, no other edits mixed in.

Note `services/shared/models.py` already exists and holds *model-routing* config
(LLM ids, pricing). Name the new file `models_db.py` or `db.py` — do not merge
them; they are unrelated concerns that happen to share a word.

After 0.5 and 0.6 land, the API→worker direction reduces to importing
`celery_app` for `.send_task()`, which is a legitimate client dependency and can
be narrowed to a string task name if desired.

**Check:** full backend suite, unchanged.

### 2.2 — Segment status as a shared enum

**Closes:** Follow-on from 0.2.
**Files:** `services/shared/`, `packages/shared/`

Statuses are bare strings across Python and TS (`pending`, `translated`,
`qa_flagged`, `approved`, `rejected`, and now `failed`). Once `failed` exists,
promote the set to one Python enum and one TS union in the shared packages, so
adding the next status is a compile error at every site rather than a grep.

Do this **after** 0.2, not with it — 0.2 is an urgent correctness fix and should
not wait on a cross-language refactor.

**Check:** `test_single_source_of_truth.py` already exists for this kind of
invariant; extend it to assert the Python enum and TS union agree.

---

## Deliberately not doing

Each of these was considered and rejected as premature. Listed with the trigger
that would change the answer, so the decision is revisitable rather than lost.

**Provider `Protocol` over DeepL/OpenRouter.** The audit flagged
`if provider == "deepl"` branching (gateway.py:139) as missing abstraction. There
are exactly two providers and no third planned. An interface today is speculative
generality; the branch is four lines and readable.
→ **Trigger:** a third provider. `escalation.py:17` already shows the in-repo
`Protocol` idiom to copy when that day comes.

**Internal API between worker and API.** Real service separation means a network
boundary, serialization, versioning, and an ops surface — for a single-team app
where both processes deploy together. 2.1 gets most of the maintainability win
for a fraction of the cost.
→ **Trigger:** worker needing to scale independently of the API, or a second
team owning one side.

**Moving `dashboard.py` queries into `crud.py`.** It is a read-only analytics
router owning its own projections — a CQRS read model, not a layer violation.
Relocating 6 joins changes no behavior and helps no one.
→ **Trigger:** a second consumer needing the same projections.

**Deleting or expanding `packages/ui`.** One `Button`, one real consumer.
Deleting means inlining it into `apps/web` (churn, no gain); expanding it is
speculative. Only cleanup worth doing: drop the `@transly/ui` dependency from
`apps/desktop/package.json:14`, since `App.tsx` never imports it.
→ **Trigger:** desktop growing real UI beyond the iframe shell.

**Hardening `GET /projects/{id}`.** Returns the derived project key to anyone
with the UUID. CLAUDE.md documents this as a deliberate key-recovery mechanism.
It is a real exposure and it is a product decision, not a bug to fix silently.
→ **Trigger:** multi-tenant use, or any deployment where project UUIDs reach
untrusted parties. If that happens, the fix is an email/OOB recovery flow, not
patching the endpoint.

---

## Sequencing and risk

```
Phase 0  ──►  Phase 1  ──►  Phase 2
0.1 lock      1.1 status fn     2.1 shared kernel
0.2 failed    1.2 split task    2.2 status enum
0.3 config    1.3 dataclass
0.4 CI        1.4 shared types
0.5 export    1.5 web hook
0.6 TM write
```

Hard dependencies: 1.3 rides with 1.2 (same function). 2.2 requires 0.2. 1.4
wants 0.4 first, so the type move is actually gated by CI. Everything else is
independent and parallelizable.

Risk: Phase 0 is all small, local, well-tested diffs — 0.4 is the only one
expected to surface new work, and that work was already broken. Phase 1 is
mechanical but 1.2 touches the hot path for every translation; land it behind
the existing `test_gateway.py` / `test_classifier.py` coverage and do not mix it
with behavior changes. Phase 2 is import-only churn — highest file count,
lowest actual risk, but merge it alone since it touches everything.

One rule for all three phases: no item here changes translation *output*. If a
diff moves a quality metric, it has done something it was not asked to do.
