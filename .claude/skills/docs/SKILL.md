---
name: docs
description: Map of docs/ — design plans and research notes, with currency status (historical vs. live roadmap). Use before architectural changes to check prior decisions, rejected patterns, and measured findings (token costs, Arabic PDF spacing).
---

# docs/ — plans & research

Two subfolders: `plans/` (design/remediation documents) and `research/` (measured investigations). **Check currency before trusting details** — several plans are historical records, not current state.

## docs/plans/

| Document | Status | What it holds |
|---|---|---|
| `execution-plan.md` | **Current — the ordered work list** | PR order for every open `consistency-remediation.md` item, a measured test/lint baseline, five added findings (N1–N5), and the owner decisions (D1–D5) that block specific items. Start here; follow its references for diagnoses. |
| `transly-implementation-plan.md` | **Historical/aspirational** — the original greenfield spec | MVP goals, per-module design patterns, phases 1–10. Many specifics never shipped as written (LangGraph, OAuth2/JWT, event sourcing, TipTap); model names superseded by `services/shared/models.py`. Read for rationale/intent only. |
| `transly-fix-plan.md` | **Historical, largely completed** | Post-review remediation: correctness, security, Alembic, circuit breakers, CI. Only notable open item: 5.2 Docker hardening (non-root/pinned digests/trivy — still not in compose files). |
| `architecture-remediation.md` | **Historical — essentially fully executed** | Phase 0–2 fixes (circuit-breaker race, `failed` status, ORM move to shared kernel). Line-number references are pre-refactor and invalid. The **"Deliberately not doing" section retains live value**: each rejected pattern (provider Protocol, internal API, DI container…) is paired with the trigger that would reverse it. |
| `transly-optimization-plan.md` | **Mixed — the main forward-looking roadmap** | Derived from two real books (10,581 + 5,775 segments). Landed: secret validation, eval harness, QA cost, escalation/TM knobs, language expansion. Still open: much of workstream B (extraction), the 5 open questions. States the three load-bearing architecture rules (shared kernel depends on nothing; model ids/pricing centralised; secrets via Settings). |
| `consistency-remediation.md` | **Current — open roadmap** | Full-repo defect sweep (2026-08-21), every finding verified against source. Phase 0 deploy-blockers (nginx buffers SSE dead in prod; rate limiter collapses to one global bucket behind nginx; uploads written before validation; middleware order strips CORS/security headers from 429s), Phase 1 contract drift (generate language constants; `ProjectStatus` py↔ts divergence; model-id scanner blind to `tencent`/`x-ai`), Phase 2 boundaries, Phase 3 hygiene. Has its own "Deliberately not doing" list with triggers. |
| `getting-started.md` | **Current** operator quickstart | 7-step local setup + smoke test. Caveat: lists `POSTGRES_PASSWORD` as required though it's absent from `.env.example` (only prod compose consumes it — see `consistency-remediation.md` 0.6). |

## docs/research/

| Document | Status | What it holds |
|---|---|---|
| `arabic-intra-word-spacing.md` | **Current and prescriptive** (optimization item B4, research-only by design) | The Arabic PDF text layer splits words at justifying diacritics (`الرّ وم` → mistranslation). Recommends the glyph-geometry fix (PyMuPDF char bboxes) over the wordlist trap; **explicitly says leave `repair_arabic_text` unchanged** meanwhile — a bad join heuristic would corrupt thousands of segments to fix a handful. Includes the must-not-join verification case. |
| `token-consumption.md` | **Current**, with implemented/proposed/retracted clearly marked | Measured 41% call reduction (6,468 → 3,820). Implemented: `has_letters` skip, duplicate memo, judge batching (`JUDGE_BATCH_SIZE=20`, 536k→27k tokens), billing `usage.cost`. Retracted-but-preserved: DeepL restoration (paid tier ~57x qwen cost), translation batching (LLM segments avg 11 chars). Key facts: one segment = three billed calls; prompt caching not applicable (prefixes under min cacheable size); `REASONING_ENABLED` deliberately defaults per measured routing-table conditions; DeepL Pro ≠ DeepL API (separate products). |

## Rules of thumb

- Before proposing an architectural pattern, check `architecture-remediation.md` "Deliberately not doing" and `transly-optimization-plan.md` "patterns to refuse" — it may already be rejected with a documented trigger for reversal.
- Before "optimizing" tokens or restoring DeepL, read `token-consumption.md` — several obvious ideas were measured and withdrawn.
- Numbers/model names in plans drift; `services/shared/models.py` is authoritative for models, `services/shared/constants.py` for languages.
