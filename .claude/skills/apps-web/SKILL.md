---
name: apps-web
description: Map of apps/web — the Next.js 14 App Router frontend (static export). Use when working on UI pages, components, React Query data flow, the API client (lib/api.ts), project-key auth caching, or SSE progress subscriptions.
---

# apps/web — Next.js 14 frontend (`@transly/web`)

Static-export SPA (`output: "export"`, `distDir: "dist"`): **no server runtime** — no Route Handlers, no SSR; everything is `"use client"` + fetch-from-browser. The Tauri desktop shell serves the exported `dist/`. One env var: `NEXT_PUBLIC_API_URL` (default `http://localhost:8000`), **inlined at build time**.

Run: `pnpm dev` (root, via Turbo) → localhost:3000. Build: `pnpm --filter @transly/web build` → `apps/web/dist`.

## Routes

`/` (home + project list) · `/dashboard` · `/projects/new` · `/projects/view?id=<uuid>` — query-param routing because static export can't prerender dynamic segments.

## Files

| File | Purpose |
|---|---|
| `next.config.mjs` | `transpilePackages: ["@transly/ui","@transly/shared"]` (workspace pkgs ship raw TS), `output: "export"`, `distDir: "dist"` — must stay in sync with `apps/desktop/src-tauri/tauri.conf.json` `build.distDir`. |
| `tailwind.config.ts` | Content globs include `../../packages/ui/src` — **load-bearing**, without it `@transly/ui` classes get purged. |
| `tsconfig.json` | Strict; `@/*` path alias (web-only, desktop lacks it). |
| `app/layout.tsx` | Root layout: Inter via `next/font/google` (fetched at **build time** — offline builds fail here), wraps children in `<Providers>`. |
| `app/providers.tsx` | Creates per-mount `QueryClient` with global `staleTime: 60s` — lists can be a minute stale unless invalidated. |
| `app/page.tsx` | Home: links to dashboard/new-project, renders `<ProjectList/>`. |
| `app/components/project-list.tsx` | Project cards from `getProjects()` — which derives the list from **localStorage keys, not the API** (empty in a fresh browser even if the API has projects). |
| `app/components/upload-form.tsx` | Upload (.docx/.pdf only) via `uploadDocument`; invalidates the documents list on success. |
| `app/components/add-project.tsx` | Home-page form that adds a project created in another browser: pulls the UUID out of a pasted link or ID and calls `ensureProjectKeyCached`. |
| `app/components/glossary-editor.tsx` | Glossary CRUD; field names must match API schema (`source_term`, `target_term`, `context`). |
| `app/components/segment-editor.tsx` | Per-segment editor: edit/save/approve/reject, QA flags by severity, retry badge, `model_used`. Computes `dir` from `RTL_LANGUAGES`. Hardcoded status strings must match `segmentStatusSchema` + API. |
| `app/dashboard/page.tsx` | Metrics: costs displayed as `value / 100_000` — **milli-cents divisor must match the API's cost unit**. Calls `ensureProjectKeyCached` in query fn. |
| `app/projects/new/page.tsx` | Project creation; **the only place the API key is captured at creation** (`setProjectKey`). Language selects driven by `SUPPORTED_LANGUAGES`/`LANGUAGE_LABELS`. |
| `app/projects/view/page.tsx` | Reads `?id=` with `useSearchParams` — **must stay wrapped in `<Suspense>`** or the export build errors. |
| `app/projects/view/project-detail.tsx` | Main workspace: upload, glossary, doc list + progress bars, Translate (shown for `ready`/`failed`) / Export DOCX (only for `reviewing`), segment column. Subscribes to SSE progress, refetches docs on terminal statuses. |
| `lib/api.ts` | **All API access.** `fetchJson` attaches `Authorization: Bearer <projectKey>`. `getProjects()` deliberately avoids admin-only `GET /projects` — fans out `getProject(id)` over localStorage ids. EventSource can't set headers → project key passed as `?token=` query param on SSE. Upload/export/delete bypass `fetchJson` (FormData/Blob/204). |
| `lib/auth.ts` | localStorage key store, prefix `transly:project_key:` — the de-facto "which projects exist" source; changing the prefix orphans every stored key. SSR-guarded. |
| `lib/queryKeys.ts` | Every React Query key. Never write a key as a literal: a mismatched one makes an invalidation silently do nothing. |
| `lib/projectKeyBootstrap.ts` | `ensureProjectKeyCached(projectId)`: recovers a lost key from public `GET /projects/{id}` (knowing the UUID is the access control — a documented, intentional gap). |

## Sync points

- Status strings in components ↔ `packages/shared` zod enums ↔ API lifecycle.
- The origin serving the app must be in the backend's `CORS_ORIGINS`. The desktop CSP is derived from `NEXT_PUBLIC_API_URL` at build time.
- Upload extension whitelist ↔ API upload validation.
- Tests: Vitest + Testing Library, `*.test.tsx` beside the component; `pnpm --filter @transly/web test`. Only the upload refetch is covered. Vitest and jsdom are held below their newest majors, which need Node 22; CI runs Node 20. Lint: `next lint` (inline config in package.json).
