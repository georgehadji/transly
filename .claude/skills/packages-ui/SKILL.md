---
name: packages-ui
description: Map of packages/ui — the shared React component library (@transly/ui). Use when adding or editing shared UI components, or debugging Tailwind class purging/merging issues in components consumed by apps/web.
---

# packages/ui — shared React components (`@transly/ui`)

Private workspace package of React 18 components styled with Tailwind utility strings. Same raw-TS entrypoint pattern as `@transly/shared` (`main`/`types`/`exports` → `src/index.ts`), so consumers must transpile it (`transpilePackages` in `apps/web/next.config.mjs`).

## Files

| File | Purpose |
|---|---|
| `package.json` | `@transly/ui` v0.1.0, private. React 18 as **peerDependencies** only; no runtime deps at all. `tsc` build/lint scripts. |
| `tsconfig.json` | Same base as packages/shared plus `DOM`/`DOM.Iterable` libs and `"jsx": "react-jsx"`. |
| `src/index.ts` | One-line barrel exporting `components/button`. The entire package surface is currently the Button. |
| `src/components/button.tsx` | `Button` (`React.forwardRef`, `displayName = "Button"`) + `ButtonProps` extending `ButtonHTMLAttributes` with `variant` (`primary|secondary|danger`, default `primary`) and `size` (`sm|md|lg`, default `md`). Composes Tailwind strings from per-variant/per-size lookup maps; incoming `className` is appended last. |

## Gotchas

- **No Tailwind config here.** Components emit Tailwind classes but the package ships no CSS — the consuming app's Tailwind `content` globs must include `packages/ui` or the classes are purged silently.
- **No `"use client"` directive** in `button.tsx`. It works because all current consumers are client components (`segment-editor.tsx`, `upload-form.tsx`, `glossary-editor.tsx`, etc. carry their own directive). Importing `Button` directly into a server component fails on the `forwardRef`.
- `className` is naively concatenated — no `clsx`/`tailwind-merge`. An override like `bg-green-600` collides with the variant's `bg-blue-600` and wins or loses on CSS source order, not prop order. Don't rely on `className` to override variant colors; add a variant instead.
- New components must be re-exported from `src/index.ts` to be visible to consumers.
