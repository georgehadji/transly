# Transly Implementation Plan

## Goal
Build an MVP of Transly: a Greek-English book/document translation platform that orchestrates DeepL + multiple LLMs via OpenRouter, uses a routing engine to pick the best translator per segment, and provides a web + desktop human-in-the-loop editor.

## Success Criteria
1. Upload DOCX and text-based PDF.
2. Translate EL↔EN using DeepL + OpenRouter models with segment-level routing.
3. Preserve basic document structure (paragraphs, headings).
4. Provide a side-by-side web editor for review/override.
5. Maintain a project glossary + translation memory (pgvector).
6. Export translated DOCX.
7. Desktop app wraps the same UI via Tauri.

---

## Architecture Recap

- **Backend**: FastAPI (Python) — API gateway, routing, orchestration.
- **Workers**: Python background jobs consuming from Valkey queue.
- **Queue/Cache/PubSub**: Valkey.
- **Database**: PostgreSQL + pgvector.
- **LLMs**: OpenRouter (GPT-4o, GPT-4o-mini, Claude 3.5 Sonnet, Gemini 1.5 Pro, reranker).
- **NMT baseline**: DeepL API.
- **Web**: Next.js 14 App Router.
- **Desktop**: Tauri + shared React components.
- **Monorepo**: `apps/web`, `apps/desktop`, `services/api`, `services/worker`, `packages/shared`, `packages/ui`.

---

## Software Architecture Paradigms & Design Patterns

### Overall Architectural Style

The system combines four complementary styles:

1. **Hexagonal Architecture (Ports & Adapters)** — Core translation domain logic is isolated from infrastructure (databases, LLM providers, file systems). Adapters implement interfaces for each external service.
2. **Pipeline Architecture** — Document processing is a sequence of discrete stages: parse → analyze → segment → translate → QA → reconstruct → export.
3. **Event-Driven Architecture** — Long-running translation jobs communicate through Valkey events/pub-sub; the frontend receives real-time progress updates.
4. **Clean Architecture layering** — Domain entities and use cases sit at the center; frameworks and drivers are at the edges.

### Per-Module Breakdown

#### 1. API Gateway / FastAPI Backend

- **Paradigm**: Asynchronous functional programming over OOP services.
- **Patterns**:
  - **Dependency Injection** — FastAPI `Depends` supplies DB sessions, config, and clients per request. This keeps routes testable and infrastructure-swappable.
  - **Repository Pattern** — All database access goes through repository classes, not raw SQL in endpoints.
  - **Unit of Work** — Each request gets one DB session that commits or rolls back as a single transaction.
  - **CQRS (lightweight)** — Read endpoints use optimized DTOs; write endpoints use command models.
  - **Circuit Breaker & Rate Limiting** — Provider-level resilience and user-level throttling.

> Rationale: FastAPI's dependency injection system is the recommended pattern for managing shared resources and keeping code modular and testable [Guide To Building Fast Backends In FastAPI In 2024](https://slashdev.io/blog/guide-to-building-fast-backends-in-fastapi-in-2024).

#### 2. Translation Router / LLM Gateway

- **Paradigm**: Strategy + Chain of Responsibility.
- **Patterns**:
  - **Strategy Pattern** — Each model/provider is a `TranslationStrategy` with a common interface (`translate(segment, context) → TranslationResult`).
  - **Chain of Responsibility / Fallback Chain** — If DeepL fails, try OpenRouter model A; if that fails, try model B.
  - **Circuit Breaker** — Per-provider health gate prevents hammering a failing provider.
  - **Retry with Exponential Backoff + Jitter** — Handles transient rate limits and 5xx errors.
  - **Model Gateway / Facade** — A single `TranslationGateway` exposes one API to the rest of the app, hiding OpenRouter/DeepL differences.

> Rationale: Production LLM systems need layered resilience — retry, fallback, and circuit breaker — to survive provider outages and rate limits [Building Reliable Agent Error Handling](https://niteagent.com/blog/2026-07-14-building-reliable-agent-error-handling-guide/). A centralized gateway also provides cost visibility and provider abstraction [LLM Gateway Architecture](https://collinwilkins.com/articles/llm-gateway-architecture).

#### 3. Document Import Engine

- **Paradigm**: Pipeline + functional data transformation.
- **Patterns**:
  - **Factory Method / Abstract Factory** — `ParserFactory.get_parser(file_extension)` returns the correct parser (DOCX, PDF, EPUB).
  - **Strategy Pattern** — Each parser implements a common `DocumentParser` interface.
  - **Pipeline** — `Reader → Extractor → Normalizer → Segmenter → AST Builder`.
  - **Visitor** — Traverse the AST to collect statistics, terminology, or apply transformations.

#### 4. Book Analysis Engine

- **Paradigm**: Functional composition of classifiers.
- **Patterns**:
  - **Strategy Pattern** — Pluggable classifiers (genre, tone, complexity).
  - **Pipeline** — `Raw text → clean → classify → extract entities → score complexity`.
  - **Template Method** — Base `Analyzer` defines the workflow; concrete analyzers override specific steps.

#### 5. Knowledge Layer (Glossary + Translation Memory)

- **Paradigm**: Repository + Retrieval-Augmented Generation.
- **Patterns**:
  - **Repository Pattern** — Abstracts PostgreSQL + pgvector operations.
  - **Cache-Aside** — Valkey caches hot glossary/TM lookups.
  - **Retriever Pattern** — Vector search fetches candidates; reranker (`cohere/rerank-v3.5`) reorders them.
  - **Unit of Work** — Glossary/TM updates are atomic.

#### 6. QA Agent Pipeline

- **Paradigm**: State machine / graph execution.
- **Patterns**:
  - **State Machine** — LangGraph models agents as nodes and transitions; each QA pass is a state transition.
  - **Chain of Responsibility** — Agents pass the segment down the chain until all checks pass or a failure flag is raised.
  - **Strategy Pattern** — Each agent (terminology, consistency, fluency, hallucination) is interchangeable.
  - **Observer** — Agent events publish to Valkey for real-time UI updates.

#### 7. Worker / Job Processing

- **Paradigm**: Event-driven / message passing.
- **Patterns**:
  - **Producer-Consumer** — API enqueues jobs; workers consume them.
  - **Saga Pattern** — Long translation jobs are split into compensatable steps; partial failures store checkpoints.
  - **Outbox Pattern** — Database changes and outgoing events are committed together to avoid lost events.

#### 8. Web Frontend (Next.js)

- **Paradigm**: Declarative functional React.
- **Patterns**:
  - **Container / Presentation** — Containers manage data fetching; presentation components render UI.
  - **Custom Hooks** — `useProject`, `useSegments`, `useTranslationProgress` encapsulate logic.
  - **State Machine** — Editor state (idle, loading, editing, saving, error) is explicit and finite.
  - **Optimistic UI** — Segment edits update the UI immediately, rolling back on server failure.
  - **Compound Components** — Complex editor UI (segment rows, toolbars, side panels) composed from small, reusable parts.

#### 9. Desktop App (Tauri)

- **Paradigm**: Same as web, plus native bridge.
- **Patterns**:
  - **Adapter / Facade** — Tauri commands adapt native OS APIs (file open/save) to the shared React layer.
  - **Singleton** — Single backend URL/config shared across the app lifecycle.

#### 10. Database & Storage

- **Paradigm**: Relational + vector hybrid.
- **Patterns**:
  - **Repository Pattern** — All persistence behind interfaces.
  - **CQRS** — Read models for editor/lists; write models for commands.
  - **Event Sourcing (lightweight)** — Store segment change history for audit and undo.

### Summary Table

| Module | Primary Paradigm | Key Design Patterns |
|---|---|---|
| API Gateway | Async functional + OOP | Dependency Injection, Repository, Unit of Work, CQRS |
| Translation Router | Strategy + Chain | Strategy, Fallback Chain, Circuit Breaker, Retry+Backoff |
| Document Import | Pipeline | Factory, Strategy, Pipeline, Visitor |
| Book Analysis | Functional composition | Strategy, Pipeline, Template Method |
| Knowledge Layer | Repository + RAG | Repository, Cache-Aside, Retriever, Unit of Work |
| QA Agents | State machine / graph | State Machine, Chain of Responsibility, Observer |
| Workers | Event-driven | Producer-Consumer, Saga, Outbox |
| Web Frontend | Declarative functional | Container/Presentation, Hooks, State Machine, Optimistic UI |
| Desktop | Web + native bridge | Adapter, Facade |
| Database | Relational + vector | Repository, CQRS, Event Sourcing |

---

## Operational Excellence: Scalability, Performance, Safety & Security

### Scalability

- **Stateless services**: `services/api` and `services/worker` are stateless; all state lives in PostgreSQL, Valkey, or object storage. This allows horizontal scaling behind a load balancer.
- **Queue-based load leveling**: Translation jobs are enqueued in Valkey and consumed by a worker pool. The API never blocks on long-running work.
- **Segment-level parallelism**: A document job is split into segments; multiple segments can be translated concurrently (bounded by a semaphore to respect provider rate limits).
- **Chapter-level sharding**: Large books are processed chapter-by-chapter; each chapter can become an independent job.
- **Database connection pooling**: Use SQLAlchemy async pool with configured `pool_size` and `max_overflow`.
- **Read replicas (future)**: Offload heavy read queries (editor lists, TM search) to read replicas.

### Modularity

- **Hexagonal / Ports & Adapters**: Core domain logic has no external dependencies. Adapters implement interfaces for LLM clients, parsers, storage, and queues.
- **Plugin architecture**: New parsers, exporters, or translation strategies are added by implementing a well-defined interface and registering in a factory.
- **Bounded contexts**: API routes, workers, and domain services map to distinct contexts (projects, documents, translation, QA, export).
- **Monorepo with clear boundaries**: `apps/*` and `services/*` cannot import across boundaries except through `packages/shared` contracts.
- **Microservices-ready**: Keep modules decoupled so they can be split into separate deployables later without rewrites.

### CPU & Memory Handling

- **I/O vs CPU separation**:
  - **Asyncio** for I/O-bound work: LLM API calls, database queries, file uploads/downloads [Mastering Python’s Concurrency](https://bitcurious.in/mastering-pythons-concurrency-asyncio-multiprocessing-and-threading-for-2024/).
  - **Multiprocessing** for CPU-bound work: OCR, PDF rendering, heavy regex/tokenization, vector embedding generation.
- **Streaming & chunked processing**:
  - File uploads use streaming parsers; never load a 100 MB DOCX fully into memory.
  - Documents are processed segment-by-segment; large chapters are iterated with generators.
- **Memory budgets**:
  - Set per-worker memory limits via Docker/cgroups.
  - Release large objects explicitly (`del doc_blob`) and rely on Python garbage collection between chapters.
- **Semaphore-gated concurrency**: Limit in-flight LLM requests with `asyncio.Semaphore` to prevent memory spikes and provider rate limits.
- **Lazy AST traversal**: Use iterators/visitors instead of materializing full trees when possible.

### Parallelization

- **Concurrent segment translation**: Within a chapter, independent segments are translated concurrently with bounded concurrency.
- **Concurrent QA agents**: Agents that do not depend on each other (e.g., terminology + fluency) run in parallel.
- **Worker pool scaling**: Increase worker processes/threads based on CPU cores and I/O wait.
- **Async LLM batches**: Where supported, batch multiple segments into one LLM call to reduce per-request overhead.
- **Parallel parsing**: Different chapters of the same book can be parsed in parallel.

### Safety & Reliability

- **Circuit breakers**: Per-provider circuit breakers prevent retry storms.
- **Exponential backoff + jitter**: Handles transient provider failures without thundering herds [Building Reliable Agent Error Handling](https://niteagent.com/blog/2026-07-14-building-reliable-agent-error-handling-guide/).
- **Timeouts**: Every external call has a strict timeout.
- **Idempotency**: Translation jobs are idempotent; rerunning the same job produces the same segment IDs and overwrites target text only when explicitly allowed.
- **Checkpointing**: Long jobs persist progress after each chapter/segment batch so crashes resume from last checkpoint.
- **Graceful degradation**: If QA agents fail, translation still completes with a warning flag.
- **Sandboxed file parsing**: Use isolated processes for parsing untrusted documents; validate MIME types and file signatures.
- **Health checks**: `/health`, `/ready`, and `/metrics` endpoints for monitoring.

### Security

Align with [OWASP Top 10 for LLM Applications](https://owasp.org/www-project-top-10-for-large-language-model-applications/):

- **LLM01 Prompt Injection**: Separate system instructions from user content; validate and sanitize text sent to models; never trust LLM output without validation.
- **LLM02 Sensitive Information Disclosure**: Do not log full prompts or translations; mask API keys; restrict access to projects.
- **LLM03 Supply Chain**: Pin dependency versions; scan images with `trivy`/`snyk`; use official base images.
- **LLM04 Data/Model Poisoning**: Validate uploaded files; quarantine and scan; maintain audit logs of glossary/TM changes.
- **LLM05 Improper Output Handling**: Treat LLM output as untrusted; no direct execution; validate before DB insertion or export.
- **LLM06 Excessive Agency**: Workers have minimal permissions; no LLM-driven tool execution with side effects.
- **LLM07 System Prompt Leakage**: System prompts stored server-side; never expose to clients.
- **LLM08 Vector/Embedding Weaknesses**: Access-controlled TM/glossary; validate retrieved examples before inclusion in prompts.
- **LLM09 Misinformation**: Human review workflow; QA agents flag hallucinations.
- **LLM10 Unbounded Consumption**: Rate limits per user; max file size; max segment length; max monthly spend alerts.

**Additional security controls**:
- **Authentication**: OAuth2 / JWT with refresh tokens.
- **Authorization**: RBAC (owner, editor, viewer) per project.
- **File upload security**: Validate extension + MIME + magic bytes; size limits; virus scanning (ClamAV or cloud) before parsing.
- **Encryption**: TLS in transit; encrypted storage at rest.
- **Secrets management**: API keys in environment variables or secret manager, never in repo.
- **CORS & CSP**: Restrict origins; content security policy for web app.
- **Audit logging**: Log project access, translation jobs, glossary changes.

---

## Self-Learning & Self-Optimization

The system should improve continuously from human feedback and operational data.

### 1. Feedback Loop

- Every human correction (approve, edit, override) is stored as a labeled training example.
- Corrections feed the **Translation Memory** immediately and the **Glossary** after validation.
- Use corrections as few-shot examples for similar future segments.

### 2. Model Selection Optimization

- Record per segment: source language, target language, genre, complexity, length, model used, cost, latency, quality score.
- Compute win rates per (segment profile → model).
- Use a lightweight classifier or **multi-armed bandit** to route segments to the model with the best cost/quality tradeoff.
- Periodically run an **LLM-as-judge** evaluation on a holdout set to validate routing decisions.

### 3. Prompt Optimization

- Maintain a registry of prompt templates with version history.
- A/B test prompts on sampled segments.
- Track win rate via human approval rate and automated metrics (BLEU, COMET, LLM-as-judge).
- Promote winning prompts; retire underperforming ones.

### 4. Terminology & Style Adaptation

- **Terminology miner**: From corrections and approved translations, extract recurring terms and propose glossary entries.
- **Style profiler**: Learn per-project style (formality, sentence length, verb mood, name handling) from approved segments and embed it into prompts.
- **Author/genre embeddings**: Cluster documents by style so future projects reuse the best profile automatically.

### 5. Quality Prediction & Active Learning

- Train a small model or heuristic to predict translation confidence from segment features.
- **Active learning**: Prioritize low-confidence segments for human review; skip high-confidence ones in future workflows.
- Use disagreement between engines (DeepL vs LLM) as an uncertainty signal.

### 6. Error Pattern Detection

- Cluster rejected/corrected segments by error type (terminology, fluency, hallucination, grammar).
- Automatically create or tune QA agents targeting the most frequent error patterns.
- Surface error trends in a dashboard.

### 7. Self-Evaluation Pipeline

- Run nightly evaluation jobs on a curated benchmark set.
- Metrics: human approval rate, COMET, BERTScore, LLM-as-judge, cost per 1,000 words.
- Alert when a model or prompt version degrades.

### 8. Continuous Fine-Tuning (Future)

- Accumulate high-quality parallel Greek-English corpora.
- Periodically fine-tune an open model (e.g., Llama 3.1/Mistral) on the project-specific dataset.
- Add the fine-tuned model as another option in the router.

### 9. Cost Optimization

- Track spend per feature, per user, per project.
- Automatically downgrade simple segments to cheaper models when quality holds.
- Batch segments to reduce per-request overhead.
- Cache repeated translations and glossary lookups aggressively.

### 10. Automated Benchmarks

- Maintain a set of golden test documents representing each supported genre.
- Re-run benchmarks after every prompt change, model addition, or parser update.
- Use benchmarks to gate deployments.

---

## Phase 1 — Repo Foundation

1. Create monorepo root with `pnpm-workspace.yaml` and `turbo.json`.
2. Add root `package.json` with shared scripts and dev dependencies.
3. Initialize Python backend:
   - `services/api/` with FastAPI skeleton.
   - `services/worker/` with Celery + Valkey broker.
   - Shared `services/shared/` for models/schemas used by both.
4. Add `infra/docker-compose.yml` with PostgreSQL + pgvector + Valkey.
5. Add `.env.example` for API keys (OpenRouter, DeepL) and DB/Valkey URLs.
6. Add `.gitignore`, `README.md`, and `AGENTS.md`.

**Key files**:
- `docker-compose.yml`
- `services/api/main.py`
- `services/worker/celery_app.py`
- `services/shared/schemas.py`
- `.env.example`

---

## Phase 2 — Web Frontend Skeleton

1. Create `apps/web/` with Next.js 14 (App Router), TypeScript, Tailwind CSS.
2. Set up `packages/ui/` as shared component library.
3. Set up `packages/shared/` for API types and validation (Zod).
4. Build base layout: sidebar, projects list, project detail shell.
5. Add TanStack Query for server state.
6. Add upload page/component.

**Key files**:
- `apps/web/app/layout.tsx`
- `apps/web/app/page.tsx`
- `apps/web/app/projects/[id]/page.tsx`
- `packages/ui/components/button.tsx`
- `packages/shared/types/project.ts`

---

## Phase 3 — Database & Knowledge Layer

1. Define SQLAlchemy models:
   - `User`, `Project`, `Document`, `Chapter`, `Segment`, `GlossaryEntry`, `TranslationMemoryEntry`.
2. Add Alembic migrations.
3. Configure pgvector extension and vector columns for TM semantic search.
4. Implement CRUD endpoints for projects, documents, glossary.
5. Implement TM insert/search with pgvector + reranking via OpenRouter `cohere/rerank-v3.5`.

**Key files**:
- `services/api/models.py`
- `services/api/crud.py`
- `services/api/routers/projects.py`
- `services/api/routers/glossary.py`
- `services/api/routers/translation_memory.py`

---

## Phase 4 — Document Import Engine

1. Implement document parser module in `services/worker/parsers/`:
   - DOCX via `python-docx`.
   - PDF text-based via `pymupdf`.
2. Convert parsed content to internal AST: Book → Chapters → Paragraphs → Sentences.
3. Segment text into translation units using `nltk` or custom sentence splitter tuned for Greek.
4. Store AST in database and create `Segment` rows.
5. Add upload endpoint that enqueues parse job.
6. Emit progress via Valkey pub/sub to frontend.

**Key files**:
- `services/worker/parsers/docx_parser.py`
- `services/worker/parsers/pdf_parser.py`
- `services/worker/parsers/segmenter.py`
- `services/worker/tasks/parse_document.py`

---

## Phase 5 — Translation Router & OpenRouter Integration

1. Create `services/worker/router/` module:
   - `classifier.py`: decides engine per segment.
   - `clients/openrouter.py`: unified OpenRouter client.
   - `clients/deepl.py`: DeepL client.
2. Routing rules:
   - Glossary/TM exact match → locked.
   - DeepL available and segment simple → DeepL.
   - Simple prose → `openai/gpt-4o-mini`.
   - Complex/literary/long → `anthropic/claude-3.5-sonnet` or `openai/gpt-4o`.
3. Build prompts with context: genre, tone, glossary terms, TM examples.
4. Track cost and latency per segment.
5. Implement translation task that processes all segments of a document.

**Key files**:
- `services/worker/router/classifier.py`
- `services/worker/router/clients/openrouter.py`
- `services/worker/router/clients/deepl.py`
- `services/worker/router/prompts.py`
- `services/worker/tasks/translate_document.py`

---

## Phase 6 — QA Agent Pipeline

1. Add LangGraph workflow in `services/worker/agents/`:
   - `terminology_agent`: enforces glossary.
   - `consistency_agent`: checks names/terms across chapter.
   - `fluency_agent`: improves target-language flow.
   - `hallucination_agent`: compares source/target for added/removed meaning.
2. Run QA as a second pass after initial translation.
3. Flag low-confidence segments for human review.
4. Store agent outputs and flags on `Segment`.

**Key files**:
- `services/worker/agents/graph.py`
- `services/worker/agents/terminology.py`
- `services/worker/agents/consistency.py`
- `services/worker/agents/fluency.py`
- `services/worker/agents/hallucination.py`

---

## Phase 7 — Web Translation Editor

1. Build side-by-side editor in `apps/web/app/projects/[id]/editor/`:
   - Left: source segments.
   - Right: target segments.
   - Click to edit, approve, reject, add comment.
2. Highlight glossary terms and QA flags.
3. Glossary editor modal.
4. Real-time progress via WebSocket or Server-Sent Events from Valkey pub/sub.
5. Trigger retranslate for a single segment.

**Key files**:
- `apps/web/app/projects/[id]/editor/page.tsx`
- `apps/web/components/segment-list.tsx`
- `apps/web/components/segment-editor.tsx`
- `apps/web/components/glossary-editor.tsx`

---

## Phase 8 — Export Engine

1. Reconstruct DOCX from translated segments using `python-docx`.
2. Preserve paragraph styles and headings.
3. Add export endpoint.
4. Download translated DOCX from web UI.

**Key files**:
- `services/worker/exporters/docx_exporter.py`
- `services/api/routers/export.py`

---

## Phase 9 — Desktop App

1. Create `apps/desktop/` with Tauri.
2. Reuse `packages/ui` components.
3. Configure Tauri to allow local file open/save dialogs.
4. Point desktop app to the same FastAPI backend.
5. Package for Windows.

**Key files**:
- `apps/desktop/src-tauri/Cargo.toml`
- `apps/desktop/src-tauri/tauri.conf.json`
- `apps/desktop/src/main.tsx`

---

## Phase 10 — Testing & Polish

1. Unit tests for parsers, segmenter, router.
2. Integration test: upload DOCX → translate → export DOCX.
3. Add healthcheck endpoints.
4. Add basic error handling and retries for OpenRouter/DeepL.
5. Dockerize `services/api` and `services/worker`.
6. Final README with setup instructions.

**Key files**:
- `services/worker/tests/test_parsers.py`
- `services/worker/tests/test_router.py`
- `services/api/Dockerfile`
- `services/worker/Dockerfile`

---

## Tech Stack Summary

| Layer | Tech |
|---|---|
| Web | Next.js 14, TypeScript, Tailwind, TanStack Query, TipTap |
| Desktop | Tauri |
| API | FastAPI, SQLAlchemy, Alembic, Pydantic |
| Workers | Celery, Valkey, Python |
| DB | PostgreSQL + pgvector |
| Cache/Queue | Valkey |
| LLMs | OpenRouter + DeepL API |
| Agents | LangGraph |
| Parsing | python-docx, pymupdf, ebooklib, pandoc |
| Export | python-docx |
| Monorepo | pnpm workspaces, Turbo |

---

## Risks & Mitigations

| Risk | Mitigation |
|---|---|
| PDF parsing quality | Start with text-based PDF; add OCR later via `marker-pdf`. |
| LLM costs | Use cheap models for simple segments; route expensive models sparingly. |
| Greek sentence splitting | Build/customize segmenter for Greek punctuation and particles. |
| Large files | Process chapters/segments asynchronously with progress updates. |
| Formatting loss | Keep AST with style metadata; reconstruct styles on export. |

---

## First Build Session (immediate next steps)

1. Scaffold monorepo and Docker services.
2. Set up FastAPI + Celery + Valkey + PostgreSQL.
3. Implement DOCX parser and segmenter.
4. Build upload endpoint and basic project UI.
5. Integrate DeepL + OpenRouter for single-segment translation.
