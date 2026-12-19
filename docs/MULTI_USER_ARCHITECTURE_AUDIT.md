# Forge HealthTech architecture and isolation audit

## Current dependency map

```mermaid
flowchart LR
  UI[React frontend] --> API[FastAPI routes and dependencies]
  API --> DB[(PostgreSQL / SQLAlchemy)]
  API --> Repo[Repository filesystem]
  API --> Mem[Memory service]
  API --> Queue[(PostgreSQL task rows)]
  Queue --> Worker[Worker]
  Worker --> Graph[LangGraph in app/agent/graph.py]
  Graph --> Provider[Provider adapters]
  Graph --> Sandbox[Docker sandbox]
  Worker --> Trace[TaskStep, AgentEvent, AgentSession, ModelCall]
  Trace --> Observer[Passive workflow observer]
  Observer --> Incidents[(User-scoped incidents)]
  Incidents --> Evaluator[Distinct-task recurrence evaluator]
  Mem --> PGMem[(agent_memories)]
  Mem --> Chroma[(Chroma vector index)]
```

## Existing implementation

- FastAPI API and bearer-token authentication live in `app/api/routes.py`, `app/api/deps.py`, and `app/security.py`.
- SQLAlchemy models are in `app/models.py`; Alembic migrations are authoritative. `Project.owner_id`, `Task.created_by`, and `ApprovalRequest.requested_by` already establish the ownership chain.
- Task execution is persisted by `app/worker.py` and `app/agent/runtime.py`, which invokes the typed `app/agent/graph.py` workflow. `TaskStep`, `AgentEvent`, `AgentSession`, `TestRun`, and `ModelCall` capture execution evidence.
- Approval writes are filesystem-safe and recoverable through `app/approval_operations.py` and `app/repository.py`; sandbox execution is isolated in `app/sandbox.py`.
- Memory uses PostgreSQL as the canonical record store and Chroma for vector search. Project repositories live under `storage/projects`.
- The React UI is a single page application in `frontend/src/App.tsx`.

## Audit findings and actions

- Registration previously made the first account an administrator. Project, analytics, and memory APIs also had administrator-wide visibility. Migration `0006_owner_permissions` normalizes existing accounts to the standard engineer role without deleting account or project data. New registrations use the same role. Project and task reads, websocket access, analytics, model-call and session history, and memory search are now owner-scoped.
- Approvals were reviewer/admin-only. Decisions and version rollback now require the associated project owner; successful sandbox test evidence and idempotent pending-state checks remain required.
- Audit history was administrator-only and lacked direct project/task references. It is now filtered by actor, and migration `0007_scoped_audit` adds nullable project/task references while preserving existing audit rows.
- Synthetic patient records were already user-owned. Synthetic doctor records now support user ownership; old ownerless synthetic directory rows remain available as shared legacy fixtures and cannot be edited by normal users.
- Project deletion and UI confirmation are implemented and covered. It blocks queued/running tasks and pending approvals, validates repository location, stages within managed storage, records an audit event, and cascades related records.
- Existing orchestration is one LangGraph workflow, not a modular specialist-agent network. The passive `app/workflow_observer` classifies stage failures into redacted owner-scoped incidents; `app/self_improvement` counts independent task evidence and does not treat retries as separate evidence. There is no root-cause proposal generator, isolated repair workspace, proposal approval lifecycle, regression benchmark runner, or agent-version deployment/rollback subsystem.

## Relationship map

```mermaid
erDiagram
  USER ||--o{ PROJECT : owns
  PROJECT ||--o{ TASK : contains
  USER ||--o{ TASK : creates
  TASK ||--o{ APPROVAL_REQUEST : proposes
  USER ||--o{ APPROVAL_REQUEST : requests
  TASK ||--o{ AGENT_EVENT : emits
  TASK ||--o{ TASK_STEP : records
  TASK ||--o{ TEST_RUN : verifies
  PROJECT ||--o{ PROJECT_FILE : indexes
  PROJECT ||--o{ CODE_VERSION : versions
  USER ||--o{ AUDIT_LOG : acts
  PROJECT ||--o{ AUDIT_LOG : scopes
  TASK ||--o{ AUDIT_LOG : scopes
```

## Remaining risks and unverified work

- A live PostgreSQL run of migrations `0006` through `0008` against a copied production-like database has not been performed here. `alembic current` could not connect to the local PostgreSQL service. Back up the database before applying migrations.
- Historical audit entries cannot be reliably assigned to a project/task where old rows did not store that association; new entries do.
- Existing projects and user memories are preserved. Project deletion removes project-scoped memory rows and Chroma IDs, repository content, version snapshots, and cascading relational rows.
- Legacy user roles are normalized only when migrations are applied. Until then, the running database must be migrated before relying on the new behavior and updated schema.
- The observer records redacted workflow-stage incidents and the evaluator counts distinct task evidence. Improvement proposals, regression comparisons, approval history, deployment, versioning, and rollback are not implemented. The current app also remains a single engineering LangGraph rather than the requested specialist-agent orchestration.
