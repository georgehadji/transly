# Execution Plan — fix everything, keep the architecture

Drafted 2026-12-09 against `main` @ `2692694`.

This is the ordered work list. It does not restate diagnoses:
`consistency-remediation.md` (2026-08-21) holds the finding, files, diff shape and
check for every item numbered `0.x`–`3.x` below. This document adds a verified
baseline, five findings that plan missed (`N1`–`N5`), and a commit order.

## Baseline (measured, Windows 11, Python 3.12.10)

| Check | Result |
|---|---|
| `consistency-remediation.md` items still open | All spot-checked items are open: 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 1.2, 1.3, 1.4, 2.1, 2.3, 3.1, 3.5 (migrate-in-`CMD`). No commit since the plan touches them. |
| Backend suite, CI env vars set | 343 passed, 2 skipped |
| Backend suite, only `SECRET_KEY` set | 5 failed (`OPENROUTER_API_KEY is not set`) — see N2 |
| Backend suite, fresh Windows venv | Does not import: `failed to find libmagic` — see N1 |
| `ruff check services` (local 0.17.6) | 11 findings: 7 × `UP017`, 4 × `UP042` — see N3 |
| `ruff check services` (CI-pinned 0.16.1) | Clean |
| Frontend lint / build | Green. `pnpm test` runs no tests (3.4). |
| CI | **Not verified.** The earlier plan reports Actions assigns no runners. |

## Architecture rules every change must hold

From `transly-optimization-plan.md` §2 and the two "Deliberately not doing" lists.

1. `services/shared` depends on nothing outside itself. (Enforced by a test since 2.1.)
2. Model ids and pricing live only in `services/shared/models.py`.
3. Settings and secrets are read only through `Settings`.
4. API and worker never import each other's internals. (2.2 narrows the residue.)
5. Module paradigms stay as the table in `consistency-remediation.md` records:
   parsers Strategy + Factory, agents fail-soft chain, router Strategy/Facade,
   tasks plain staged functions, dashboard inline read model.
6. Rejected patterns stay rejected unless their trigger fires: provider
   `Protocol`, internal API, DI container, fail-closed limiter, SSE transport
   rewrite, generated status enums, dashboard service layer.
7. No diff changes translation output, routing tiers or prompt text.

## New findings

### N1 — Backend cannot be imported on Windows — **done (PR 1)**
`python-magic` needs a system `libmagic`; Windows has none, and the README
supports Windows explicitly (`-P solo`). `services/api/requirements.txt` now
installs `python-magic-bin` on Windows instead.

### N2 — Five worker tests need a provider key the docs do not mention — **done (PR 1)**
`EmbeddingClient` raises without `OPENROUTER_API_KEY`. Both `tests/conftest.py`
files now set dummy keys before importing `services`. They are not in a shared
parent `conftest.py` because environment variables override `.env`, so dummy
values there would break the live evals in `services/worker/evals`.

### N3 — Lint result depends on which ruff is installed — **done (PR 1)**
CI pinned `ruff==0.16.1` inline and nothing pinned it for developers. The pin
moved to `requirements-dev.txt`, which CI installs too. The 11 findings come only
from 0.17.6, so no source change was needed. When upgrading ruff: `UP017` is a
safe autofix, but ignore `UP042`, because `StrEnum` changes the `str()` and
`format()` output of the status enums.

### N4 — Pydantic protected-namespace warnings — **done (PR 10)**
Fields `model_used` and `model_performance` collide with the `model_`
namespace. Set `model_config = ConfigDict(protected_namespaces=())` on those two
schemas. Do not rename the fields; they are API contract.
**Check:** suite runs with zero `UserWarning`.

### N5 — Stale docs beyond 3.6 — **done (PR 10)**
- `package.json` description says "Greek-English"; 26 languages are supported.
- `CLAUDE.md` names one reranker, `README.md` a five-model chain. Reconcile both
  to `services/shared/models.py`.

## Changes to the diagnoses

What implementing the items showed to be different from `consistency-remediation.md`:

- **0.3, size:** a cap inside the upload handler is too late. Starlette spools the
  whole body to disk before auth or handler code runs. The cap is an ASGI
  middleware, `BodySizeLimitMiddleware`.
- **0.3, type:** dropping `application/octet-stream` outright rejects ordinary
  `.docx` files on Windows, and PDFs with bytes before the header everywhere. That
  answer is now confirmed by file signature.
- **0.4:** with the new order, request logging does record rate-limited requests.
- **0.6:** adding `POSTGRES_*` to `.env` stopped the API from starting, because
  `Settings` rejected unknown keys. Compose also never read the root `.env`, so
  `SECRET_KEY` and `CORS_ORIGINS` were blank too; `--env-file .env` is required.
- **0.2:** no `resolve_client_ip` or `trusted_proxies` setting is needed. uvicorn already
  does this through `FORWARDED_ALLOW_IPS`. nginx now replaces `X-Forwarded-For`,
  because uvicorn takes the first, client-supplied entry when it trusts every peer.
- **Found while verifying PR 3:** every upload failed with a 500 in the production
  images, because kombu's Redis dependencies were not installed. CI missed it:
  the tests mock `send_task`.
- **1.3:** deriving the vendors from `MODEL_PRICING` would have dropped `cohere` and
  `voyageai`, whose rerankers are not priced there. The scanner now accepts any
  vendor and exempts MIME types.
- **1.4:** no `EMBEDDING_DIMENSIONS` constant. Comparing the column with the constant
  it is built from proves nothing, so a test pins the model and dimension as a pair.
- **1.1:** Python keeps `RTL_LANGUAGES`, because the generator needs it. The drift
  check is a test, not a CI step, so it also runs locally.
- **2.1:** no re-export is left in `services/api`; every importer uses the new path.
  Importing `services.shared.constants` never needed a `SECRET_KEY`; importing the
  database modules did and still does.
- **2.5:** measured on 10,000 segments and 50 terms, the per-term queries took 3.5 s
  and one fetch matched in Python 0.2 s. Python's `casefold` also matches a final
  sigma (`ς`) with `σ`, which `ILIKE` did not, so Greek terms can match more segments.
- **2.4:** the "add a project" form is always shown, not only for an empty list,
  because a second browser may already hold some projects.
- **2.3:** checked in a browser. PR 10 added the automated test.
- **2.2:** `DocxExporter` was not the only coupling left. `routers/segments.py` also
  imports `TranslationMemory`, and adds approved segments inline. A test now pins
  both imports so no third one appears. `pymupdf` is gone from the API image;
  `python-docx` stays until export is a task (D2).
- **3.2:** no `Button` overrides a variant's color today, so no `tailwind-merge`.
- **3.4:** the skipped parser tests became one test on a PDF it generates itself, so
  the headers and headings of a real book are no longer checked anywhere.
- **3.5, pins:** pip constraints files cannot hold extras such as `celery[redis]`, so
  both services include `services/requirements.txt` instead.
- **3.5, trivy:** not added. It would turn CI red on findings in base images that this
  repository cannot fix, so it needs a severity policy from the owner first.
- **3.5, digests:** pinned images no longer pick up security patches by themselves.
  Someone, or Dependabot, has to move the digests.
- **3.3:** the CSP was not the only thing blocking a packaged app. It calls the API
  from `https://tauri.localhost` (`tauri://localhost` outside Windows), which the
  default `CORS_ORIGINS` rejects. This is documented in `.env.example`.

## Order of work

One PR per row. Gate for every PR: backend suite green, `ruff check services`
clean, `pnpm lint && pnpm build` green.

| PR | Items | Why here |
|---|---|---|
| 1 (done) | N1, N2, N3, split `requirements-dev.txt` (from 3.5) | CI is reported dead, so the local gate must be trustworthy first. |
| 2 (done) | 0.5, 0.4, 0.3, 0.6 | Small, unit-testable correctness fixes. See "Changes to the diagnoses". |
| 3 (done) | 0.2, 0.1, missing broker dependency | Both need the prod compose stack to verify. 0.1 has no unit test; run the `curl -N` smoke check. |
| 4 (done) | 1.3, 1.4, 1.5 | Guards and one deletion. No decisions needed. |
| 5 (done) | 1.1 | Generator + drift check. Must precede 3.1. |
| 6 | 1.2 | Blocked on the data audit (decision D1). |
| 7 (done) | 2.1 | Alone, pure import move. |
| 8 (done) | 2.3, 2.5, 2.4 (UI hint only) | Independent. |
| 9 (done) | 2.2 dispatch half | Removes worker imports from the API. Export half deferred (D2). |
| 10 (done) | 3.1, 3.2, 3.4, rest of 3.5, 3.6, N4, N5 | Hygiene, batched. |
| 11 (done) | 3.3 | After decision D3. |

## Decisions needed from the owner

- **D1 (blocks 1.2):** run `SELECT DISTINCT status FROM projects` on production.
  Any `completed` row turns 1.2 into a data migration.
- **D2 (2.2 export half):** make DOCX export an async task? It changes the
  download UX. Default: defer.
- **D3 (3.3):** resolved: the unused Vite SPA in `apps/desktop` is deleted.
- **D4 (3.6):** resolved: `AGENTS.md` deleted in favour of `CLAUDE.md`.
- **D5 (CI):** enable Actions runners in repository settings. Nothing above can
  be validated in CI until then.

## Out of scope

- `GET /projects/{id}` key recovery: deliberate; trigger is multi-tenant use.
- Workstream B (extraction) and the open questions in `transly-optimization-plan.md`: feature work, not fixes.
- Arabic intra-word spacing: `docs/research/arabic-intra-word-spacing.md` says leave `repair_arabic_text` unchanged.
