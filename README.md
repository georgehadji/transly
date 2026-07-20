# Transly

Book and document translation platform with DeepL + LLM routing, human-in-the-loop review, and web + desktop apps. Currently supports Greek, English, Swedish, and Arabic, designed to make adding more languages straightforward.

## Features

- **Document import**: DOCX and text-based PDF parsing with language-aware segmentation
- **Translation routing**: DeepL + OpenRouter (GPT-4o, GPT-4o-mini, Claude 3.5 Sonnet) with segment-level routing
- **Language support**: Greek (`el`), English (`en`), Swedish (`sv`), Arabic (`ar`) — expandable via a single constants file
- **RTL support**: Arabic target/source text is rendered right-to-left in the web editor
- **Translation Memory**: pgvector semantic search + OpenRouter reranker (`cohere/rerank-v3.5`)
- **Glossary**: per-project terminology enforced in prompts and QA
- **QA agents**: terminology, consistency, fluency (LLM judge), hallucination detection
- **Web editor**: inline segment editing, approve/reject, QA flag display, real-time progress
- **Export**: DOCX reconstruction from translated segments
- **Dashboard**: cost, quality, and model performance metrics
- **Self-learning**: feedback loop records approvals/edits/rejections and approved segments feed TM
- **Desktop**: Tauri app wrapping the web UI
- **Security**: file magic-byte validation, rate limiting, security headers, request logging

## Quick Start

### 1. Environment

```bash
cp .env.example .env
# Edit .env and add your OPENROUTER_API_KEY and DEEPL_API_KEY
```

### 2. Start everything with Docker

```bash
docker compose -f infra/docker-compose.yml up -d
```

This starts PostgreSQL + pgvector, Valkey, the FastAPI service, and a Celery worker.

### 3. Run the web app

```bash
pnpm install
pnpm dev
```

Then open http://localhost:3000

### 4. Run the desktop app

```bash
cd apps/desktop
pnpm tauri dev
```

The desktop app loads the web app from `http://localhost:3000`.

## Development without Docker

```bash
# Start infrastructure
docker compose -f infra/docker-compose.yml up -d postgres valkey

# Install Python dependencies
pip install -r services/api/requirements.txt
pip install -r services/worker/requirements.txt

# Run API
uvicorn services.api.main:app --reload --port 8000

# Run worker (in another terminal)
celery -A services.worker.celery_app worker -l info -P solo
```

Use `-P solo` on Windows to avoid multiprocessing issues.

## Production deployment

```bash
cp .env.example .env
# Fill in production secrets, DB passwords, and API keys
docker compose -f infra/docker-compose.prod.yml up -d
```

## Running tests

```bash
python -m pytest services/api/tests services/worker/tests -v
```

## Adding a new language

1. Add the ISO-639-1 code and display label to:
   - `services/shared/constants.py`
   - `packages/shared/src/types/project.ts`
2. If DeepL supports it, add the code to `DEEPL_SUPPORTED` in `services/shared/constants.py`.
3. If the language is RTL, add it to `RTL_LANGUAGES` in both files above.
4. Add DeepL API mapping in `services/worker/router/clients/deepl.py` if required.
5. Update `SegmentClassifier._script_matches_language` in `services/worker/router/classifier.py` if the new script needs custom detection.
6. Add/update tests and run `python -m pytest services/api/tests services/worker/tests -v`.

## Project Structure

```
Transly/
├── apps/
│   ├── web/              # Next.js web app
│   └── desktop/          # Tauri desktop app
├── packages/
│   ├── shared/           # Shared types and validation
│   └── ui/               # Shared React components
├── services/
│   ├── api/              # FastAPI backend
│   ├── worker/           # Celery background workers
│   └── shared/           # Shared Python schemas
├── infra/
│   ├── docker-compose.yml
│   ├── docker-compose.prod.yml
│   └── nginx.conf
└── docs/
    └── plans/
        └── transly-implementation-plan.md
```

## License

MIT
