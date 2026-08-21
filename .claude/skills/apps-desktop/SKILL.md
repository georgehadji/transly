---
name: apps-desktop
description: Map of apps/desktop — the Tauri v1 shell that serves the web app's static export. Use when working on the desktop bundle, Tauri config/CSP, the Rust crate, or the (currently unused) Vite SPA wrapper.
---

# apps/desktop — Tauri v1 shell (`@transly/desktop`)

A pure webview wrapper around `apps/web`: **zero Rust↔JS IPC** (no `invoke_handler`, no custom commands). Tauri **v1** — don't apply v2 CLI/API docs.

## Two entry points that disagree

- **Tauri path (the real product)**: `src-tauri/tauri.conf.json` → `devPath: http://localhost:3000`, `distDir: ../../web/dist`. Dev/build hooks run `pnpm dev`/`pnpm build` in `../web`. Run with `cd apps/desktop && pnpm tauri dev`.
- **Vite SPA (dead weight)**: `index.html` → `src/main.tsx` → `src/App.tsx`, a chrome header + `<iframe src="http://localhost:3000">` on port 1420. Nothing in the Tauri config references it — it only runs via `pnpm --filter @transly/desktop dev`, and it's what root Turbo `pnpm build` builds (never the Tauri bundle or the Rust crate).

## Files

| File | Purpose |
|---|---|
| `package.json` | ESM. Declares `@tauri-apps/api`, `@transly/ui`, `@transly/shared` — **all three unused by src/**. No lint/test scripts, so root `pnpm lint`/`test` skip this package. |
| `vite.config.ts` | Port 1420, `strictPort: true` (dev fails hard if taken), ignores `src-tauri/` in the watcher. |
| `tsconfig.json` | Strict, `noEmit`; `pnpm build` runs `tsc` first so a type error in `src/` breaks the build. No `@/*` alias. |
| `src/App.tsx` | Header + iframe with hardcoded `WEB_APP_URL = "http://localhost:3000"` (no env var). The `onError` fallback effectively never fires for navigation failures — users see a blank frame. |
| `src/App.css` | Just the three `@tailwind` directives — **never expanded**: there is no Tailwind/PostCSS config in this package, so all Tailwind classes in `App.tsx` are unstyled. |
| `src-tauri/tauri.conf.json` | Allowlist `shell.open` only; window 1400×900; updater off. CSP `connect-src` **hardcodes `http://localhost:8000`** — must track `NEXT_PUBLIC_API_URL` or API calls are blocked in packaged builds. `bundle.icon` is an **empty array** despite `icons/` being populated → default icons. No `package` block, so productName/version come from `Cargo.toml` (0.1.0). |
| `src-tauri/Cargo.toml` | tauri 1.5 with `shell-open` feature — must stay in sync with the allowlist entry. `custom-protocol` default feature required for release builds to serve `distDir`. |
| `src-tauri/src/main.rs` | Minimal: `tauri::Builder::default().run(generate_context!())`. |
| `src-tauri/build.rs` | `tauri_build::build()` one-liner. |
| `src-tauri/icons/*` | Full generated icon set — currently referenced by nothing (see `bundle.icon`). |
| `src-tauri/Cargo.lock` | Committed on purpose (binary crate). |

## Sync points

- `tauri.conf.json` `build.distDir` ↔ `apps/web/next.config.mjs` `distDir: "dist"`.
- CSP `connect-src` ↔ `NEXT_PUBLIC_API_URL` ↔ backend `CORS_ORIGINS`; CSP also lacks an SSE origin for any non-localhost deployment.
- Cargo `shell-open` feature ↔ `allowlist.shell.open`.
