# Phase 1 — Forge HealthTech Architecture Refactoring Plan

## Audit scope and target-source caveat

This is a source-based, read-only architecture audit of the repository as it exists at audit time. The requested master implementation prompt and its Section 6A text were not present in the repository files searched. Therefore, the target below is a proposed decomposition derived only from the components explicitly enumerated in the Phase 1 request. Before implementation, reconcile names, boundaries, contracts, and the specialist-agent roster against the authoritative Section 6A prompt. No application files, schemas, migrations, environment variables, or project data were changed for this audit.

## Executive assessment

The current application has a functioning FastAPI service, a durable database-backed task worker, a single LangGraph engineering workflow, provider adapters, bounded candidate-code self-correction, isolated Docker testing, human approval with recoverable application, and a passive workflow-failure observer. It does not implement a modular seven-specialist agent system or a closed-loop self-improvement workflow. The `app/self_improvement` package currently only counts repeated incident evidence across independent tasks; it does not evaluate or execute improvements.

Existing functionality that must be preserved includes owner-scoped API access, task/event persistence, checkpoint/resume behavior, provider-call metrics, semantic memory retrieval and persistence, sandbox isolation, candidate validation/redaction, approval decision constraints and recovery, version snapshots/rollback, incident privacy, worker recovery, and healthcare demo endpoints/models.

## Current architecture

```mermaid
flowchart LR
  UI[React frontend] --> API[FastAPI app/main.py + api/routes.py]
  API --> DB[(SQLAlchemy / PostgreSQL)]
  API --> Cache[Redis best-effort notifications]
  API --> Queue[(DB task queue)]
  Worker[app/worker.py] --> Queue
  Worker --> Runtime[agent/runtime.py]
  Runtime --> Graph[agent/graph.py: one engineering StateGraph]
  Graph --> Provider[agent/providers.py]
  Graph --> Sandbox[Docker sandbox + testing]
  Runtime --> Memory[memory service: PostgreSQL + Chroma]
  Runtime --> Observer[workflow_observer.observe_failure]
  API --> Evidence[self_improvement.recurring_patterns]
  Observer --> Incidents[(AgentIncident rows)]
  Evidence --> API
  Runtime --> Approval[ApprovalRequest]
  API --> ApprovalOps[approval_operations.py]
  ApprovalOps --> Workspace[project files + version snapshots]
```

The worker calls the runtime; the runtime builds and invokes the graph and persists results. The observer is synchronous persistence/classification called by the runtime on stage and runtime failures. Pattern counting is exposed through API imports; there is no independent observer service or improvement execution loop.

## Target architecture (proposed from requested component list)

```mermaid
flowchart LR
  API[API / task submission] --> EM[Execution manager]
  EM --> EW[Engineering workflow]
  EW --> Orch[Main orchestrator]
  Orch --> State[Typed shared graph state]
  Orch --> Route[Conditional router]
  Route --> A1[Specialist agent 1]
  Route --> A2[Specialist agent 2]
  Route --> A3[Specialist agent 3]
  Route --> A4[Specialist agent 4]
  Route --> A5[Specialist agent 5]
  Route --> A6[Specialist agent 6]
  Route --> A7[Specialist agent 7]
  EW --> CP[Checkpoint manager]
  CP --> DB[(Durable task/checkpoint persistence)]
  EW --> Approval[Human approval + version manager]
  Observer[Independent workflow observer] --> Collector[Event collector]
  Collector --> Detector[Failure detector]
  Detector --> Classifier[Incident classifier]
  Classifier --> Pattern[Pattern detector]
  Pattern --> Eval[Improvement evaluator]
  Eval --> Root[Root-cause analyzer]
  Root --> Repair[Repair agent]
  Repair --> Regression[Regression evaluator]
  Regression --> Proposal[Proposal manager]
  Proposal --> Version[Version manager / approval lifecycle]
  Proposal --> DB
  EW --> Events[(Persisted workflow events)]
  Events --> Observer
  Improvement[Improvement workflow] --> Pattern
```

The seven specialist labels and task allocation are deliberately not invented: Section 6A is needed to populate their names and contracts. A target independent observer should consume persisted events asynchronously or through a clear boundary and must not become a hidden dependency of the engineering graph. Existing production approval of project code should remain distinct from approval/deployment of agent improvements unless Section 6A explicitly unifies them.

## Component implementation status

| Requested component | Status | Source evidence / gap |
|---|---|---|
| Main orchestrator | Partial | `app/agent/runtime.py` dispatches a task into one graph, but there is no coordinating multi-agent orchestrator. |
| Seven specialist agents | Missing | No specialist-agent modules or agent registry; `graph.py` defines stages in one graph. |
| Typed LangGraph state | Implemented (basic) | `AgentState(TypedDict, total=False)` in `app/agent/graph.py`; not a richer validated domain contract. |
| Conditional routing | Implemented (limited) | Resume-node selection and test/correction routing in `build_graph`; linear workflow otherwise. |
| Execution manager | Partial | `app/worker.py` claims/requeues DB tasks and `runtime.run_task` executes them; not a domain-level modular execution manager. |
| Checkpoint manager | Partial | Runtime persists graph snapshots to `Task.checkpoint` / `checkpoint_node`; no isolated manager abstraction. |
| Independent workflow observer | Missing as independent service; partial inline observer | `app/workflow_observer/observer.py` classifies and records failures, invoked synchronously by runtime. |
| Event collector | Partial | Runtime persists `AgentEvent` and `TaskStep`, worker also writes events; no normalized independent collector component. |
| Failure detector | Partial | Graph wrapper catches node failures and runtime catches task-level exceptions; no independent detector. |
| Incident classifier | Partial | `classify_failure` implements a small stage/error mapping. |
| Pattern detector | Partial | `recurring_patterns` counts distinct task IDs by user/category; not temporal, semantic, or causal pattern analysis. |
| Improvement evaluator | Missing | No evaluation of candidate improvements, benefit, risk, or evidence threshold beyond recurrence flag. |
| Root-cause analyzer | Missing | No causal analysis component. |
| Repair agent | Partial, different scope | Graph `correct` retries candidate application code after test failure; it does not repair the agent/system based on recurring incidents. |
| Regression evaluator | Partial, different scope | Candidate changes are tested in Docker and rerun after correction; no evaluation suite for proposed agent improvements. |
| Proposal manager | Missing | No improvement proposal lifecycle, review state, or proposal persistence. `ApprovalRequest` covers user project-code changes. |
| Version manager | Partial, different scope | `CodeVersion`, snapshots, rollback and recovery cover approved project files; no agent/prompt/workflow version management. |
| Engineering workflow | Implemented (single graph) | `app/agent/graph.py`: analyze, plan, inspect, generate, test, bounded correct, review, report. |
| Improvement workflow | Missing | No graph/job coordinating detection through validated, approved improvement. |

## Current-to-target file map

“Active” means reachable from application imports/calls or covered by direct tests; it does not claim every branch is used in production.

| Current path(s) | Current responsibility, dependencies, and use | Proposed destination / action | Risks and compatibility notes |
|---|---|---|---|
| `app/agent/__init__.py` | Package docstring; active package namespace. | Keep as compatibility facade or transition to `app/agents/`. | Preserve old import paths during staged migration. |
| `app/agent/graph.py` | Engineering StateGraph, typed state, stage functions, validation, conditional resume/test route; imports sandbox/path safety/redaction/testing/provider. Active from runtime and direct graph tests. | Split into `workflows/engineering/graph.py`, `state.py`, routing and nodes; orchestrator/agents call documented ports. | Large split; preserve graph node names/checkpoint key compatibility and test/correction behavior. |
| `app/agent/runtime.py` | DB execution/session lifecycle, checkpoint persistence, memory retrieval, events, observer calls, approvals/reports/evaluation. Active from worker and integration tests. | Move orchestration boundary to `execution/manager.py`; extract checkpoint, event, memory, approval and persistence ports. | Highest coupling; avoid importing API or ORM models from specialist nodes. Preserve `run_task` as adapter until callers migrate. |
| `app/agent/providers.py` | Chat protocol, Groq adapter, local fallback, retries and metrics; imports config and observability. Active from runtime/graph; provider tests. | `providers/chat/` or infrastructure adapters; retain protocol boundary. | Observability imports DB/context; avoid provider-to-workflow circular imports. |
| `app/agent/observability.py` | Persists model-call metadata using DB and task context; provider calls it. Active when provider used. | `observability/model_calls.py` infrastructure adapter. | Keep prompts/secrets out; preserve nullable task context. |
| `app/agent/context.py` | ContextVar task correlation; used by runtime and provider metrics. | `execution/context.py` or shared observability context. | Keep one canonical ContextVar; duplicate modules split correlation. |
| `app/workflow_observer/observer.py` | Failure classification and idempotent `AgentIncident` insert; ORM dependency. Active from runtime and tests. | `observer/` event consumer + classifier/repository adapters. | Current synchronous call can affect task transaction; decouple with durable event semantics and preserve tenant scoping/idempotence. |
| `app/self_improvement/evidence.py` | Pure distinct-task recurrence counter. Active via API route and direct test. | `improvement/patterns/` evidence stage, retaining function compatibility. | Existing endpoint output/meaning should remain stable; recurrence is evidence, not a proposal. |
| `app/worker.py` | DB task/test queue, stale recovery, heartbeat, sandbox readiness, runtime invocation. Active process entry point. | `execution/worker.py` adapter around execution manager. | Deployment command compatibility; worker and runtime currently own overlapping lifecycle/persistence responsibilities. |
| `app/approval_operations.py` | Durable, recoverable approval-triggered filesystem application, snapshots and decisions. Active from API startup/routes and tests. | `approvals/operations.py` or `projects/versioning/`; retain separate project-code approval domain. | Filesystem/DB compensation and idempotence are critical; do not conflate with agent-version deployment. |
| `app/api/routes.py`, `app/api/deps.py`, `app/api/__init__.py` | Routes combine auth, projects/tasks, execution launch, analytics/incidents, healthcare demo, approval/version operations; deps auth. Active app entry. | Keep transport layer in `api/`; move domain operations to application services/use cases. | Many existing clients/tests import routes directly; preserve endpoints and response shapes. |
| `app/main.py` | FastAPI setup, startup/shutdown, ORM registration, worker/recovery/memory/cache setup. Active entry point. | `api/app.py` and composition root/bootstrap modules. | Startup ordering and deployment import (`app.main:app`) are compatibility-sensitive. |
| `app/models.py` | Central ORM entities: auth, projects/tasks, events/checkpoints, approvals/versions, incidents, metrics, healthcare demo. Imports `db.Base`; imported across all layers. | Split ORM models by domain only after explicit metadata/migration design; canonical model imports/facade initially. | High circular-import and Alembic metadata risk; this phase must not alter schema/migrations. |
| `app/schemas.py` | Pydantic API request/response contracts for auth/projects/tasks/approval/demo. | `api/schemas/` or bounded-context schemas; API-only contracts. | Avoid using transport schemas as workflow state or DB entities. |
| `app/db.py`, `app/config.py` | Engine/session/base and settings. Broad infrastructure imports. | `infrastructure/database/` and config composition boundary. | Keep one Base/engine/settings source through compatibility shims. |
| `app/memory/{factory,chroma,postgres,providers,models,service}.py` | PostgreSQL canonical records plus Chroma vector index and embedding adapters; used at startup and task runtime. | `memory/` bounded context with domain service and infrastructure adapters. | Preserve pending reindex recovery, metadata scoping, current imports and optional health behavior. |
| `app/{repository,sandbox,testing,path_safety,redaction,security,cache}.py` | Shared project filesystem, isolated execution, test command selection, path safety, secret redaction, auth primitives, Redis/cache. Active across API/worker/agent. | `infrastructure/` adapters and `shared/security` primitives, grouped by actual domain. | Avoid broad `common` dependency that invites cycles; filesystem safety and redaction are trust boundaries. |
| `migrations/**`, `alembic.ini` | Versioned schema history; active deployment infrastructure. | Remain migration authority; any future model change gets separately reviewed migrations. | Explicitly out of scope for architecture-only Phase 1 implementation pending approval. |
| `tests/test_agent_*.py`, `tests/test_workflow_observer.py`, `tests/test_task_checkpoint_resume.py` | Graph outcomes/validation, observer/evidence, worker restart/checkpoint tests. | Split by target bounded context while retaining regression characterization. | Avoid moving tests before stable new import contracts; retain legacy facade tests during transition. |
| Other `tests/test_*.py` | API workflow, approvals, memory, security, sandbox, provider, healthcare defect detectors, worker queue. | Re-home/group by domain only after behavior/API contracts remain stable. | Keep data isolation and no-live-resource assumptions; existing suite is broad preservation evidence. |
| `examples/healthcare_defects/**` | Synthetic defect examples; not part of agent runtime. | Keep under examples or healthcare demo domain. | Do not accidentally treat as specialist-agent implementation. |
| `docs/**`, `README.md`, root config/container files | Operational/API/architecture docs and runtime configuration. | Update architecture/workflow docs with verified target after implementation. | Existing docs already describe current single graph and observer; avoid treating them as source truth for code. |

No `workflows/` Python package currently exists. The only LangGraph implementation found is `app/agent/graph.py`.

## Dependency migration strategy

1. Establish dependency direction: API/worker adapters → application use cases → domain contracts; workflow nodes and agents depend on ports/contracts; infrastructure implements persistence, providers, sandbox, memory, and event ports. Domain/workflow modules must not import FastAPI routes.
2. Introduce stable contracts and compatibility facades before relocation. Keep `app.agent.runtime.run_task`, provider names, event kinds, API endpoints, ORM metadata, checkpoint representation, and task status values stable while internals move.
3. Extract the existing engineering workflow intact before introducing specialist behavior. Characterize current node names/state keys and preserve resume compatibility; version checkpoint payloads only with an explicit migration/compatibility reader (no DB schema required for JSON payload changes, but persisted rows exist).
4. Move side effects behind injected ports: checkpoint store, event collector, memory service, approval gateway, model provider, sandbox runner. Keep the worker as composition root and pass concrete dependencies down.
5. Implement observer as a separate consumer of durable events/incidents. Use idempotency keys and owner/project scope. Keep current incident API and evidence semantics while adding pattern/evaluation stages.
6. Build improvement workflow as isolated stages with proposal state and regression evidence; never let it apply application or agent changes without the specified approval lifecycle. Define versioning semantics before wiring deployment/rollback.
7. Migrate imports in slices with temporary re-exports; remove compatibility imports only after repository-wide import search and tests show no callers.

## Import changes and cycle controls

- Replace `runtime.py`'s direct `observe_failure` call with a durable event/incident port so observer code does not depend on runtime internals.
- Ensure `api.routes` calls application services rather than importing the evidence algorithm and handling business logic inline.
- Keep `agent`/specialist packages independent of `api`, `worker`, ORM implementation, and concrete DB sessions.
- Separate type-only contracts from infrastructure imports; avoid `models.py` importing workflows or application services.
- Preserve the current `models` registration behavior required by `main.py`, Alembic, and `approval_operations.py` until metadata is deliberately reorganized.
- `agent.providers` → `agent.observability` → DB/models is a concrete coupling path; replace it with an injected metrics recorder or narrow protocol to keep provider adapter portable.
- Tests currently import concrete old paths. Re-export old names through a deprecation window and update tests incrementally.

## Test migration strategy

- First preserve and run the current test suite as a baseline when implementation is authorized; this audit did not run tests.
- Keep characterization tests for graph output/statuses, conditional correction, cancellation, checkpoint resume, stale task recovery, approval safety/recovery, owner isolation, incident idempotence, distinct-task evidence, memory scoping, sandbox boundary, and API response compatibility.
- Add focused unit tests for each new specialist contract, orchestrator routing decision, manager idempotence, checkpoint compatibility, observer independence, pattern threshold, evaluator decision, root-cause evidence handling, repair isolation, regression comparison, proposal transitions, and version rollback.
- Add workflow integration tests using fake providers, fake sandbox, and isolated DB fixtures; no real provider/Docker dependency should be required for core orchestration tests.
- Add import-graph/cycle checks and verify the production entry points `app.main:app` and `app.worker` after each relocation.
- Keep migration/schema tests and migration diffs separate from this application refactor; no schema alteration is implicit in these steps.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Section 6A unavailable, causing wrong names/contracts | Obtain and reconcile authoritative Section 6A before coding target-specific modules. |
| Persisted task checkpoints become unreadable after graph split | Preserve key/node names; add compatibility fixtures from real current snapshots and a versioned reader before changing shape. |
| API routes/runtime contain intertwined domain logic | Extract use cases incrementally behind unchanged endpoints and task entry points. |
| ORM centralization creates import cycles or breaks Alembic discovery | Keep model registration facade, import-graph checks, and migration metadata verification. |
| Observer shares task transaction and can affect execution | Use durable event boundaries, retries, idempotence, and explicit failure isolation. |
| Existing approval/version semantics confused with proposal approval | Keep project-code and agent-improvement approval domains separate until requirements say otherwise. |
| Seven agents add cost/latency or duplicate responsibility | Define specialist scope, invocation policy, shared state contract, budgets, and fallback before implementation. |
| Agent repairs alter trusted runtime without validation | Isolated worktree/sandbox, regression gate, proposal review, immutable version record, explicit rollback. |
| Changes unintentionally expose healthcare/project data to agents | Reuse owner/project scoping, redaction, least-privilege context assembly, and synthetic-only fixtures. |

## Ordered implementation stages

1. **Target reconciliation:** acquire Section 6A; define the exact seven specialists, workflows, contracts, approval and deployment policy. No code change until approved.
2. **Characterization baseline:** inventory current public imports, API/status/event contracts, checkpoint examples, and run existing tests in the approved implementation phase.
3. **Core boundary extraction:** define typed state/contracts and ports; separate execution manager/checkpoint/event recording from current runtime while preserving a compatibility entry point.
4. **Engineering workflow modularization:** split current graph into nodes/router/workflow package without changing behavior; preserve bounded correction, candidate isolation, approval gating, and checkpoint resume.
5. **Specialist orchestration:** implement main orchestrator and seven Section 6A-defined specialists, routing and shared typed state; connect through existing execution manager.
6. **Observer separation:** normalize event collection; implement independent failure detection/classification and recurrence pattern detection consuming persisted events/incidents.
7. **Improvement workflow:** add evaluator, root-cause analysis, isolated repair, regression evaluation, and proposal lifecycle. No autonomous application absent explicit approved policy.
8. **Version lifecycle:** add improvement-specific version records/rollback/deployment only after approval and storage semantics are agreed; preserve current project `CodeVersion` flow.
9. **Compatibility cleanup and docs:** migrate tests/imports, remove temporary facades only after downstream search, update docs, and review any migration needs separately.

## Acceptance criteria

- Section 6A is reconciled and every named target component has a concrete module, contract, owner, and test.
- Seven distinct specialist agents are demonstrably invoked by orchestrator routing; no component is counted solely due to a filename.
- Typed state and conditional routing are exercised by deterministic tests, including resume and failure paths.
- Execution and checkpoint managers preserve task persistence, restart recovery, and prior checkpoint compatibility.
- Observer consumes persisted events independently of engineering execution; collection, detection, classification, and pattern logic are testable separately and remain owner-scoped/idempotent.
- Improvement evaluation, root-cause analysis, isolated repair, regression comparison, proposal approval, version tracking, and rollback have explicit tested lifecycle transitions.
- Existing API, user approval, project snapshots/rollback, memory, sandbox, privacy, worker, and healthcare demo behavior is preserved.
- No import cycles; API and worker entry points initialize; all applicable regression tests pass.
- No database schema or migration change occurs without a separate reviewed scope and migration plan.

## Audit conclusion

Actual gaps: seven-agent orchestration, a dedicated execution/checkpoint abstraction, independent event-observing service, full failure-to-proposal improvement lifecycle, improvement-specific regression evaluation, proposal manager, and agent/workflow version management. Existing partial matches are explicitly narrower: one engineering graph, one bounded code-correction step, synchronous incident observation, recurrence counting, and project-code snapshot/version support. Proposed implementation should begin with target reconciliation, then extract current execution/workflow boundaries while preserving durable contracts, before building the specialist and improvement workflows.
