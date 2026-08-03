# Agent Guidelines

## Project Overview

Transly is a book/document translation platform. It currently supports Greek, English, Swedish, Arabic, and Korean (expandable), uses DeepL + multiple LLMs via OpenRouter, routes segments to the best engine, and provides a human-in-the-loop editor in web and desktop (Tauri) form.

## Build Commands

- `docker compose -f infra/docker-compose.yml up -d` — start full stack
- `docker compose -f infra/docker-compose.yml up -d postgres valkey` — start only infrastructure
- `cd services/api && alembic upgrade head` — run database migrations
- `uvicorn services.api.main:app --reload --port 8000` — run API
- `celery -A services.worker.celery_app worker -l info -P solo` — run worker (Windows)
- `pnpm dev` — run web app
- `cd apps/desktop && pnpm tauri dev` — run desktop app

## Architecture Conventions

- **Backend**: FastAPI with SQLAlchemy async, Pydantic v2, dependency injection, repository pattern.
- **Workers**: Celery with Valkey broker/result backend.
- **Frontend**: Next.js 14 App Router, TypeScript, Tailwind, TanStack Query.
- **Desktop**: Tauri serving the exported Next.js static app.
- **Monorepo**: pnpm workspaces + Turbo.

## Code Style

- Python: PEP 8, type hints, async/await for I/O, multiprocessing for CPU-bound work.
- TypeScript: strict mode, functional React components, custom hooks for data logic.
- All external API calls must use circuit breakers, retries, and timeouts.
- Never commit secrets or API keys.

## Testing

- Write unit tests for parsers, router, agents, and utility functions.
- Maintain at least one end-to-end integration test: upload → translate → export.
- Run tests with: `python -m pytest services/api/tests services/worker/tests -v`

## Security

- Validate file uploads with magic bytes (python-magic).
- Rate limiting is enforced via Valkey (120 req/min per IP).
- Security headers are added to all responses.
- API keys live in `.env`, never in code.
