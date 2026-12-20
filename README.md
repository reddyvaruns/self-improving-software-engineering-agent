# Forge — Self-Improving Software Engineering Agent

Forge is a local engineering workspace for projects, tasks, agent planning, sandboxed verification, owner-approved changes, and persistent task memory. It is designed for synthetic engineering demos and local development. Agent-generated files are never written into a project until its owner approves them.

## Current implementation

Implemented modules include a FastAPI v1 API, PostgreSQL SQLAlchemy schema and Alembic migrations, password authentication/JWTs, owner-scoped project/repository APIs, a PostgreSQL-backed durable task queue and worker, task events and WebSockets, a LangGraph agent workflow, a passive workflow failure observer and distinct-task evidence counts, Groq chat adapter with an explicit offline planning fallback, Docker-only test execution, owner-approved file application and version snapshots, user-scoped Chroma semantic memory, audit/analytics endpoints, a synthetic healthcare demo, and a React/TypeScript interface.

Current workspace verification (2026-12-19): backend suite **86 passed, 2 skipped, 20 subtests passed**; frontend **4 tests passed** and the TypeScript/Vite production build passed. Additive PostgreSQL migrations `0009`–`0011` were applied successfully. The improvement workspace uses persisted, anonymized incident evidence and immutable prompt/config versions; approval/deployment is disabled until `FORGE_IMPROVEMENT_APPROVER_IDS` is configured in the application environment. No Compose deployment is claimed. See the implementation audit and checklist for exact benchmark and environment limits.

## Architecture

- Frontend: React + TypeScript + Vite, served by Nginx in Compose.
- Backend: FastAPI under `/api/v1`, SQLAlchemy, PostgreSQL, Redis event notifications, LangGraph.
- Structured memory/application data: PostgreSQL; vector memory: a dedicated ChromaDB server backed by the persistent `chroma_data` volume in Compose. Direct development can use `CHROMA_PERSIST_DIRECTORY` for embedded persistent storage.
- Execution: Docker containers created per run with no network, read-only root filesystem, bounded memory/CPU/PIDs, filtered source copy, and cleanup. There is no host-execution fallback.
- Governance: every generated code change is stored as a pending approval and only applied after the project owner approves it. A snapshot is saved before applying.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/DATABASE.md](docs/DATABASE.md), [docs/API.md](docs/API.md), [docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md), [docs/SECURITY.md](docs/SECURITY.md), and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).


## Application Screenshots

Forge provides a web-based workspace for managing healthcare software projects, running AI engineering tasks, reviewing generated code, and monitoring the self-improvement lifecycle.

### Engineering Dashboard
![Forge Engineering Dashboard](docs/screenshots/dashboard.png)

### Healthcare Projects
![Healthcare Projects](docs/screenshots/Healthcare_projects.png)

### AI Engineering Agent
![AI Engineering Agent](docs/screenshots/ai-engineering-agent.png)

### Human Code Approval
![Code Approvals](docs/screenshots/Code_approvals.png)

### Self-Improvement Lifecycle
![Self-Improvement Lifecycle](docs/screenshots/self_improvement.png)

## System Architecture

The following diagram illustrates Forge's architecture, including the frontend, backend, agent workflow, isolated execution, human approval, persistent memory, and self-improvement lifecycle.

![Forge System Architecture](docs/screenshots/architecture.png)


## Environment and prerequisites

- Python 3.12+ (project inspected with Python 3.13.4).
- Node.js 20+ and npm for frontend development/build.
- PostgreSQL 16+ (existing PostgreSQL 19 can be reused; pgvector is not required).
- Redis 7+.
- Docker Engine and Compose for isolated execution and container deployment.
- A Groq chat API key/model for code generation. An embeddings endpoint must be configured separately; a Groq chat credential is not assumed to provide embeddings.

The application reads `.env` without overwriting process-level variables. It never writes secrets into Postgres. **Do not replace the existing `.env`.** `.env.example` lists optional memory and internal improvement approval settings.

Required configured values include `DATABASE_URL`, `REDIS_URL`, `APP_SECRET_KEY` or `JWT_SECRET_KEY`, and `APP_PORT`. Agent chat uses `LLM_PROVIDER`, `LLM_API_KEY`, and `LLM_MODEL`. Semantic memory additionally needs `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL`, and `EMBEDDING_API_KEY`; Chroma storage can be set with `CHROMA_PERSIST_DIRECTORY`.

## Run with existing PostgreSQL and Redis

The default Compose file reuses host PostgreSQL and Redis services. It creates no PostgreSQL or Redis container and does not publish database ports. It does start the backend, a durable task worker, frontend, and a private ChromaDB server with a persistent volume. The app containers map `localhost` service URLs to `host.docker.internal`; set `APP_DATABASE_HOST` or `APP_REDIS_HOST` if those services live on a different host.

```powershell
docker compose up --build -d
```

Apply schema migrations before the backend starts in the container entrypoint. Only the worker receives the Docker socket, for isolated test execution. Local URLs (when healthy): frontend `http://localhost:5173`, backend `http://localhost:8000`, OpenAPI `http://localhost:8000/docs`.

For machines without reachable PostgreSQL/Redis, opt into the separate local fallback (persistent volumes, no public DB ports):

```powershell
docker compose -f docker-compose.yml -f docker-compose.local-infra.yml up --build -d
```

That explicit fallback creates new local Postgres/Redis containers. It is not the default when reusing existing infrastructure.

Stop the selected stack with the matching `docker compose ... down`; volumes remain. Do not use `down -v` unless you intend to delete persistent database, Redis, and Chroma data.

## Run services directly

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another terminal, install frontend dependencies and run Vite:

```powershell
Set-Location frontend
npm ci
npm run dev
```

## Tests

Backend tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Frontend component tests (after `npm ci`):

```powershell
Set-Location frontend
npm test
```

See [IMPLEMENTATION_AUDIT.md](IMPLEMENTATION_AUDIT.md) and [ENVIRONMENT_ASSESSMENT.md](ENVIRONMENT_ASSESSMENT.md) for actual integration evidence and current environment limitations. Docker and native Node dependency availability vary by session; a successful build alone is not evidence of a live integration.

## Healthcare demo

The healthcare routes only activate when `HEALTHCARE_DEMO_ENABLED=true`, `USE_SYNTHETIC_PATIENT_DATA=true`, and `REAL_PATIENT_DATA_ENABLED=false`. Patient and doctor labels must begin `SYNTHETIC-`. The demo is educational, not clinically validated, and provides no diagnoses, treatment guidance, or clinical decisions. Deliberately defective examples live separately under `examples/healthcare_defects`.

## Troubleshooting

- `/health/live` checks that the API process responds; `/health/ready` reports PostgreSQL, Redis, Docker sandbox and memory status.
- If memory is not ready, verify Chroma is installed and the embedding endpoint/model credentials are configured. The API reports memory unavailable rather than silently using lexical similarity.
- If Docker tests are unavailable, check Docker Engine, the sandbox image cache, and the Docker socket group for the backend container. Generated code is never run on the host as a fallback.
- If startup cannot connect to PostgreSQL or Redis, readiness remains degraded; existing `.env` values are not modified automatically.
