---
name: apps-desktop
description: Map of apps/desktop — the Tauri v1 shell that serves the web app's static export. Use when working on the desktop bundle, Tauri config/CSP, or the Rust crate.
---

# apps/desktop — Tauri v1 shell (`@transly/desktop`)

A pure webview wrapper around `apps/web`: **zero Rust↔JS IPC** (no `invoke_handler`, no custom commands). Tauri **v1** — don't apply v2 CLI/API docs.

It has no frontend code of its own: `src-tauri/tauri.conf.json` points at `http://localhost:3000` in dev and `../../web/dist` in builds, and its hooks run `pnpm dev`/`pnpm build` in `../web`. Run with `cd apps/desktop && pnpm tauri dev`.

## Files

| File | Purpose |
|---|---|
| `package.json` | Only the `tauri` script. Root `pnpm build`/`lint`/`test` skip this package, and CI never compiles the Rust crate. |
| `tauri.js` | Wraps the Tauri CLI: for `dev` and `build` it adds the origin of `NEXT_PUBLIC_API_URL` to the CSP `connect-src`. **Always go through `pnpm tauri`**; calling the CLI or `cargo build` directly gives an app that cannot reach any API. |
| `src-tauri/tauri.conf.json` | Allowlist `shell.open` only; window 1400×900; updater off. No `package` block, so productName/version come from `Cargo.toml` (0.1.0). |
| `src-tauri/Cargo.toml` | tauri 1.5 with `shell-open` feature — must stay in sync with the allowlist entry. `custom-protocol` default feature required for release builds to serve `distDir`. |
| `src-tauri/src/main.rs` | Minimal: `tauri::Builder::default().run(generate_context!())`. |
| `src-tauri/build.rs` | `tauri_build::build()` one-liner. |
| `src-tauri/icons/*` | Full generated icon set; `bundle.icon` lists the five that installers need. |
| `src-tauri/Cargo.lock` | Committed on purpose (binary crate). |

## Sync points

- `tauri.conf.json` `build.distDir` ↔ `apps/web/next.config.mjs` `distDir: "dist"`.
- Packaged app origin (`https://tauri.localhost` on Windows, `tauri://localhost` elsewhere) ↔ backend `CORS_ORIGINS`, whose default does not include it.
- That origin is HTTPS on Windows, so expect the webview to block a plain `http://` API anywhere but localhost.
- Cargo `shell-open` feature ↔ `allowlist.shell.open`.
