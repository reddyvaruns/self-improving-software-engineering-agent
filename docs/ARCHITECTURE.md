# System architecture

## Workflow module update (2026-12-19)

The graph implementation now lives under `app/workflows/engineering_workflow`; `app.agent.graph` re-exports its public compatibility surface. `app.agents.orchestrator_agent` owns the orchestrator, execution/checkpoint managers, shared workflow state, routing, and seven specialist subagents. Specialist output is validated before it can enter candidate state. Required docs and code review are gates before a task can request owner approval.

Workflow failure observation is a separate durable consumer. It advances a database cursor over persisted events and creates owner-scoped incidents idempotently. The observer service has no Docker socket. The internal improvement service aggregates only redacted incident fields, creates immutable candidate snapshots in dedicated Forge tables, and applies them through a separate approved-version pointer. Candidate prompt/config payloads are never returned by the API. User project snapshots remain a separate model and storage path.

## Internal improvement boundary (2026-12-19)

The internal workspace is a logical PostgreSQL namespace (`improvement_proposals`, `forge_agent_versions`, `forge_agent_runtime_state`, and `forge_agent_deployments`), not a user repository directory. Current generated targets are specialist prompts and the bounded correction-round workflow setting. Runtime reads only the active immutable snapshot; candidate state is inert until an allowlisted human approves and deploys it. Sandbox timeout is also represented in version snapshots and bounded at runtime. Other routing rules and internal tool implementations are not yet candidate-generatable.

```mermaid
flowchart LR
  UI[React + TypeScript] -->|REST / WebSocket| API[FastAPI /api/v1]
  API --> DB[(PostgreSQL)]
  API --> R[(Redis notifications)]
  API --> M[LangGraph agent]
  M --> L[Configured chat provider]
  M --> C[Chroma persistent vector index]
  C --> E[EmbeddingProvider]
  M --> S[Docker sandbox]
  M --> A[Human approval]
  A -->|approved files only| P[Project workspace]
  M --> O[Passive workflow observer]
  O --> I[(Owner-scoped failure incidents)]
  I --> V[Internal evidence and benchmark evaluator]
  V --> Q[(Isolated improvement proposal)]
  Q --> H[Allowlisted human approval]
  H --> AV[Immutable Forge agent version]
  AV --> AR[(Active version pointer)]
```

FastAPI owns authentication, authorization, schema validation, orchestration, audit logs and API responses. SQLAlchemy models store users, projects, tasks, execution events, approvals, test runs and synthetic demo entities. The existing memory module keeps canonical structured memory in PostgreSQL and embeddings in Chroma. Redis carries best-effort task event notifications; PostgreSQL remains the durable event history.

The browser reads all product data from API endpoints. It does not fabricate analytics. Agent state changes and events are written to PostgreSQL. Task stream WebSockets deliver the persisted timeline. A task runs in a background worker using LangGraph; a failed third-party chat call falls back to a limited local planner which does not generate code.

Generated candidate files are tested from a filtered temporary copy in an ephemeral Docker container. Candidate files and a diff are stored in a pending approval. Only the owning project user can approve changes for application. Existing changed files are backed up to version snapshots before application.

## Boundaries and limitations

- PostgreSQL is authoritative for product and structured memory records; no pgvector extension is required.
- Chroma and embedding operations can fail independently. Pending PostgreSQL records can be reindexed; full two-store atomicity is not claimed.
- Redis notifications are expendable because every event is also in PostgreSQL.
- Docker sandbox requires a local Docker daemon and a preloaded compatible image; there is no host code execution fallback.
- Compose deployment, OAuth, refresh tokens, distributed job queues, and full user-journey end-to-end coverage remain incomplete until verified.
