# Transly — Getting Started

Follow these steps to run the project locally after the fix-plan implementation.

## 1. Environment configuration

Copy the example environment file and fill in real secrets:

```bash
cp .env.example .env
```

Required values in `.env`:

- `OPENROUTER_API_KEY` — your OpenRouter API key
- `DEEPL_API_KEY` — your DeepL API key
- `SECRET_KEY` — a strong random string used to derive project API keys
- `POSTGRES_PASSWORD` — production compose file only; the development database uses fixed credentials

Optional: adjust `CORS_ORIGINS` if the web app runs on a different URL.

## 2. Start infrastructure

Start PostgreSQL and Valkey via Docker:

```bash
docker compose -f infra/docker-compose.yml up -d postgres valkey
```

## 3. Run database migrations

The API no longer auto-creates tables; Alembic manages the schema.

```bash
cd services/api && alembic upgrade head
```

## 4. Start backend services

In separate terminals:

```bash
# API server
uvicorn services.api.main:app --reload --port 8000

# Celery worker (Windows)
celery -A services.worker.celery_app worker -l info -P solo
```

## 5. Start the web app

```bash
pnpm install
pnpm dev
```

The web app should open at `http://localhost:3000`.

## 6. Build the web app for the desktop client

The Tauri desktop app serves the exported Next.js static build.

```bash
cd apps/web
pnpm build
```

Then run the desktop app:

```bash
cd apps/desktop
pnpm tauri dev
```

## 7. End-to-end smoke test

1. Open the web UI.
2. Create a new project.
3. Upload a `.docx` file.
4. Start translation.
5. Wait for the document status to become `reviewing`.
6. Review/approve segments and export the translated document.

The frontend automatically stores the project API key in `localStorage` and sends it with every project-scoped request.

## Verification commands

Run the test suite:

```bash
python -m pytest services/api/tests services/worker/tests -v
```

Validate Docker Compose configuration (requires `.env`):

```bash
docker compose --env-file .env -f infra/docker-compose.prod.yml config
```

## Notes

- `GET /projects/{id}` is currently public so the frontend can recover a lost project API key. Harden this for production by protecting the endpoint and adding a separate admin recovery flow.
- The desktop app no longer uses an iframe to `localhost:3000`; it serves the exported Next.js static app directly via Tauri.
