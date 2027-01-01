---
name: infra
description: Map of infra/ — Docker Compose (dev + prod) and nginx config — plus the root build/CI files (ci.yml, package.json, turbo.json, ruff.toml, .env.example). Use when changing deployment, CI, compose services, nginx, or environment variables.
---

# infra/ + root build & CI files

## infra/

| File | Purpose |
|---|---|
| `docker-compose.yml` | Dev stack: `postgres` (pgvector pg16), `valkey` (8), `api`, `worker` (celery `-c 2`). Build context is the **repo root** (`..`). All ports published to host; API fixed at 8000. `env_file: ../.env` is mandatory (compose fails without it) and explicit `environment:` entries override it. Storage is a host bind mount `../storage:/app/storage` shared api↔worker. Hardcoded `transly/transly/transly` creds — dev only. |
| `docker-compose.prod.yml` | Prod stack: same four + `nginx:alpine`. **Only nginx publishes a port (80:80)** — DB/Valkey/API reachable solely on the Docker network. Worker `-c 4`, `restart: unless-stopped`. Required with **no default**: `POSTGRES_PASSWORD` (compose refuses to start without it), `CORS_ORIGINS`, `SECRET_KEY`. Always pass `--env-file .env` from the repo root: compose otherwise looks for `.env` in `infra/` and blanks all three. Pre-flight with `docker compose --env-file .env -f infra/docker-compose.prod.yml config`. `FORWARDED_ALLOW_IPS=*` makes uvicorn take the client address from nginx, so rate limits are per user; it is only safe while nothing but nginx can reach the API. Storage is named volume `transly_storage`. No TLS anywhere; a TLS proxy or load balancer in front would again merge all users into one address, for nginx's own limit too. |
| `migrate` service (both compose files) | One-shot `alembic upgrade head` from the API image. `api` and `worker` wait for it to succeed; nothing else migrates. |
| `nginx.conf` | Full nginx config (mounted over `/etc/nginx/nginx.conf`, ro). Proxies everything to `upstream api:8000`. Rate limit `120r/m burst=20` — duplicates the API's own Valkey limiter at the same nominal rate. `client_max_body_size` must track `MAX_UPLOAD_SIZE_MB`. Security headers at `http` level. Shared `proxy_*` directives sit at `server` level: a location that declares its own `proxy_set_header` or `add_header` loses all inherited ones. The `/progress` location raises the read timeout for SSE. `X-Forwarded-For` is **replaced**, not appended, because the API trusts it. |

## Root files

| File | Purpose |
|---|---|
| `.github/workflows/ci.yml` | Two independent parallel jobs. `python`: pgvector+valkey service containers → `pip install -r requirements-dev.txt` → `alembic upgrade head` → `ruff check services` → full pytest. `SECRET_KEY` must be ≥32 chars even for migrations (config validates at import). `node`: pnpm install → lint → test → build (builds the web export — never the Tauri bundle or Rust). `pnpm/action-setup@v4` deliberately has no `version:` — `package.json#packageManager` is authoritative and setting both errors. |
| `package.json` | Root scripts delegate to Turbo; `db:up`/`db:down` wrap the dev compose. `packageManager: pnpm@9.0.0` is what CI uses. `dev:api` starts only Postgres and Valkey in containers, then uvicorn on the host. `db:up` starts the whole stack despite its name. |
| `pnpm-workspace.yaml` | `apps/*` + `packages/*` only — `services/` is deliberately outside the JS workspace. |
| `turbo.json` | Turbo 2 (`tasks` key). `build` → `^build`, outputs `.next/**`, `dist/**`; `test` depends on `build`; `lint` never cached. |
| `requirements-dev.txt` | Both services' runtime requirements plus pytest and the pinned `ruff==0.16.1`. The one install for local checks and CI; the Docker images use only the per-service files. |
| `ruff.toml` | `line-length = 100`; rule set pinned explicitly (`E4,E7,E9,F,I,UP`) because ruff defaults shift between releases — pair with the version in `requirements-dev.txt` (0.17.6 reports 11 extra findings). `extend-immutable-calls` for FastAPI DI is pre-staged for bugbear even though `B` isn't currently selected. |
| `.env.example` | Template for the required `.env`: provider keys, both DB URLs (asyncpg + psycopg), three Valkey logical DBs (0=cache/1=broker/2=results), storage, `SECRET_KEY` (≥32 chars, rotating it invalidates every project API key), optional `ADMIN_API_KEY` (unset → list route 404s), CORS, `MAX_UPLOAD_SIZE_MB=100`, and `POSTGRES_*`, which only the prod compose file reads. A test loads this template through `Settings`. |

## Sync points

- nginx `client_max_body_size` must be at least `MAX_UPLOAD_SIZE_MB` + 1 (MB).
- nginx `limit_req_zone` rate ↔ `RATE_LIMIT_PER_MINUTE`.
- Ruff version in `requirements-dev.txt` ↔ `ruff.toml` rule set.
- `CORS_ORIGINS` ↔ wherever the web app is served, plus the desktop app's own origin (see `apps-desktop`).
- Base images in the Dockerfiles and the prod compose file are pinned by digest, so security patches arrive only when someone moves the digest. The Python digest appears twice in each Dockerfile. Dev compose and CI use floating tags. There is no image scan (trivy).
