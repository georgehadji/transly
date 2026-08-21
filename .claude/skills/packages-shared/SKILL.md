---
name: packages-shared
description: Map of packages/shared — the TS types/validation package (@transly/shared) shared by web and desktop. Use when editing language lists, zod schemas, status enums, or API response types, or when a change must stay in lockstep with services/shared Python constants.
---

# packages/shared — TS types & validation (`@transly/shared`)

Private workspace package consumed by `apps/web` and `apps/desktop` via `workspace:*`. Ships **raw TypeScript**: `main`/`types`/`exports` all point at `src/index.ts`, so every consumer must transpile it (`apps/web/next.config.mjs` sets `transpilePackages: ["@transly/ui", "@transly/shared"]` — a new consumer that skips this fails to build).

## Files

| File | Purpose |
|---|---|
| `package.json` | `@transly/shared` v0.1.0, private. `build`/`dev` = `tsc`, `lint` = `tsc --noEmit`. |
| `tsconfig.json` | ES2022, `moduleResolution: Bundler`, strict. `lib` is ES2022 only — no DOM. `dist/` output is effectively unused (entrypoints resolve to `src/`). |
| `src/index.ts` | Barrel: re-exports `types/project` and `types/document`. Everything public flows through here. |
| `src/types/project.ts` | **The most lockstep-sensitive file in the repo.** `SUPPORTED_LANGUAGES` (26-code `as const` tuple), `SupportedLanguage`, `LANGUAGE_LABELS` (native-script), `RTL_LANGUAGES` (`ar, he, fa, ur`), zod enums (`projectStatusSchema`, `documentStatusSchema`, `segmentStatusSchema`), glossary + project create/response schemas and inferred types. |
| `src/types/document.ts` | Plain TS interfaces (deliberately no zod — server already validates via Pydantic): `DocumentResponse`, `QaFlag(s)`, `SegmentResponse`, `ProgressEvent`, `DashboardResponse`. |

## Lockstep rules (Python ↔ TS)

Enforced by `services/worker/tests/test_single_source_of_truth.py`, which **regex-scrapes the raw TS source** — formatting is load-bearing, not just values:

- `SUPPORTED_LANGUAGES` must match `services/shared/constants.py`. Scraped with `r"SUPPORTED_LANGUAGES = \[(.*?)\] as const"` — renaming the variable, moving `as const`, or switching to a spread breaks the test's parse.
- `segmentStatusSchema` must match `services/shared/schemas.py::SegmentStatus`. Scraped with `r"segmentStatusSchema = z\.enum\(\[(.*?)\]\)"` — keep the literal `z.enum([...])` call shape.

**Unguarded mirrors** (keep in sync by hand): `RTL_LANGUAGES`, `LANGUAGE_LABELS`, `documentStatusSchema`, everything in `document.ts`. Known divergence: TS `projectStatusSchema` has 4 values incl. `"completed"`, but Python `ProjectStatus` has 3 with `COMPLETED = "archived"` — the backend never emits `"completed"`.

## Gotchas

- `zod` is a **devDependency** but is imported at runtime by `project.ts`; it works only because consumers (apps/web) bring their own zod via pnpm hoisting. `apps/desktop` declares this package but has no zod — safe only while desktop imports nothing zod-bearing.
- `"zh"` means Simplified Chinese; Traditional must become a separate code (`zh-Hant`), never a display toggle.
- Languages `ja`–`ur` (the 16 from Hy-MT2 coverage) route through OpenRouter only — deliberately absent from `DEEPL_SUPPORTED` in `constants.py`.
- `projectFieldsSchema` stays a bare `z.object` so `projectResponseSchema` can `.extend()` it (`.refine()` returns `ZodEffects`, which has no `.extend()`); the source≠target refinement is applied separately to create and response schemas, and is **client-side only** — Python doesn't enforce distinctness.
- `document.ts` statuses are typed `string`, not the enum unions; `DashboardResponse` money fields are milli-cents integers (`total_cost_milli_cents`), not dollars; `ProgressEvent.type` is a closed union (`connected|status|progress|error`) — a new server event type won't typecheck at consumers.

## Adding a language

Follow the full checklist in root `CLAUDE.md` ("Adding a new language") — this file is step 1's TS half; never edit it alone.
