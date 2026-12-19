# Implementation checklist and progress

## Advanced self-improvement validation (2026-12-19)

- [x] Added reproducible eight-category task fixtures and paired baseline/candidate replay using identical inputs; results persist the dataset hash, task inputs, per-task scores, duration, and provider-reported usage.
- [x] Added critical-regression and minimum measured-delta promotion gates. Existing authorized human approval is still required after benchmark replay.
- [x] Added tests for the eight-task fixture, paired input consistency, honest reporting of unexecuted repository tests, and critical regression rejection.
- [x] Re-ran backend suite (**88 passed, 2 skipped, 20 subtests passed**), frontend suite (**4 passed**), frontend type check/build, and read live PostgreSQL migration head (`0011_model_usage_metrics`). Live readiness returned ready.
- [ ] Implement candidate generation for routing rules, LangGraph definitions, and internal tool configurations/implementations; support isolated source-code candidate workspace and controlled release artifact deployment.
- [ ] Replace output-contract replay with same-task isolated repository replay and actual mandatory tests, critical-defect checks, correction counts, and validated regression metrics. Current result is not evidence of compiled or tested software changes and is not statistically generalizable.
- [ ] Run live provider benchmark and full PostgreSQL lifecycle including authorized approval, deployment failure recovery, monitoring-triggered rollback. No external model call or live promotion was made.
- [ ] Configure `FORGE_IMPROVEMENT_APPROVER_IDS`: sign in as the intended reviewer, read their `id` or `email` from authenticated `GET /api/v1/auth/me`, place exact comma-separated ID/email values in the backend runtime/hosting configuration, then restart. Current process value is unset; `.env` remains unchanged.

> **Current status (2026-12-19):** See the latest “Internal self-improvement milestone” addendum for current backend/frontend verification, PostgreSQL migration head, operational limits, and approval configuration. The older dated entries below are historical.

This checklist tracks the master build prompt in `Pasted text.txt`. Statuses reflect work performed in this workspace; unchecked items have not been implemented or verified.

## Internal self-improvement milestone (2026-12-19)

- [x] Added incident evidence evaluation with distinct-task recurrence, severity/impact/confidence scores, and a three-task minimum; unverified/non-failed evidence is excluded.
- [x] Added structured root-cause reports identifying workflow component/stage and linking hashed references to actual incidents and persisted failed workflow events; raw event messages and task/project IDs are omitted from internal reports.
- [x] Added isolated candidate generation in dedicated PostgreSQL records. Current generated targets are specialist prompts and bounded workflow correction rounds; candidates do not write files or affect active users until approved and deployed.
- [x] Added positive/negative provider-backed prompt benchmarks, actual workflow routing checks for correction-round config, critical regression rejection, elapsed duration, and provider-reported token/cost capture where available.
- [x] Added immutable agent snapshots, active version pointer, reviewer decisions, deployment journal, separate deploy action, interrupted deployment recovery, and guarded rollback. User code snapshots remain separate.
- [x] Added authenticated improvement APIs and a React workspace for evidence/patterns, RCA, proposal comparison, decisions, versions, deployment and rollback. Candidate prompt contents are withheld from API responses.
- [x] Added PostgreSQL migrations `0010_forge_improvement_lifecycle` and `0011_model_usage_metrics`; configured PostgreSQL 19 migrated from `0008` to `0011` without table-data resets.
- [x] Added lifecycle tests for evidence threshold, RCA references/traces, candidate isolation, mandatory regression gates, rejection, approval/deployment, rollback, crash recovery, prompt privacy/authentication, routing config, and usage metrics.
- [ ] Configure `FORGE_IMPROVEMENT_APPROVER_IDS` in the backend runtime to enable approval/deployment. It is not set in the current environment; approval controls correctly remain disabled. `.env` was not modified.
- [~] Benchmark cost is populated only when the provider reports cost. Failure recurrence/correction-attempt measurements are null for prompt-only isolated benchmark cases. Full task-level baseline comparisons and candidate generation for routing rules/internal tools remain incomplete; no metric is fabricated.
- [x] Final verification after this milestone: backend **86 passed, 2 skipped, 20 subtests passed**; frontend **4 passed**; TypeScript/Vite production build passed; authenticated live overview returned HTTP 200 with version 1 active and prompt contents withheld.

## 0. Environment discovery

- [x] Inspect project root and development environment: backend, frontend, migrations, tests, Dockerfiles, Compose files, documentation, and existing `.env` present.
- [x] Inspect available Python runtime: Python 3.13.4; project `.venv` dependencies were installed from `requirements.txt`.
- [x] Read environment variable names without displaying values.
- [x] Check configured PostgreSQL endpoint: authenticated SQL connection to `engineering_agent` on PostgreSQL 19 passed.
- [x] Check configured Redis endpoint: Redis PING passed; existing `redis:7` container reused.
- [x] Check Docker and Compose: Docker Desktop Engine 29.10.2/API 1.57 reached via named pipe and official temporary CLI; Docker Compose command unavailable.
- [x] Check dependency availability: backend requirements installed into `.venv`; npm CLI remains absent, frontend build ran in Docker.
- [x] Recheck environment variable loading: 66 `.env` assignments parse; relevant service/provider/storage settings are present (secret values withheld).
- [x] Recheck configured application/frontend ports: API host port 8000 was confirmed free; Chroma binds loopback 8001; frontend 5173 was not started.
- [x] Verify PostgreSQL authentication and `pg_available_extensions`: authenticated to `engineering_agent`; PostgreSQL 19 reports pgvector unavailable. No `CREATE EXTENSION` attempt was made.
- [x] Verify Redis PING and application behavior: PING, Pub/Sub, and disposable rate limiter check passed; unique key cleared.
- [x] Verify Docker Engine: Docker info, image build, real worker container execution, resource flags, timeout, and cleanup passed. Compose remains unavailable.
- [x] Verify Groq API authentication and configured model: authenticated model-list request returned 200 and configured model was present; no key or response body printed.
- [x] Verify ChromaDB persistence: app-factory memory write/retrieval passed across app-process and Chroma container restarts using its named volume and local MiniLM embeddings.
- [x] Check Git repository state: this directory is not a Git repository.
- [x] Verify authenticated PostgreSQL query and inspect existing schema: database was empty before migration; Alembic head now `0002_execution_reliability` with 26 public tables.
- [x] Verify Redis PING (passed).
- [ ] Verify Compose service state/interpolation: blocked because Docker Compose is unavailable; source YAML parses and only worker declares Docker socket.
- [x] Preserve existing `.env` and `.gitignore`; neither was edited.

## 1. Project foundation

- [~] Backend dependencies installed; FastAPI TestClient health endpoints passed against live services while a worker heartbeat was active. API worker heartbeat is removed after the probe.
- [~] React + TypeScript frontend production image built successfully; npm CLI/browser automation remain unavailable locally.
- [~] Versioned FastAPI, Pydantic schemas, authz, and routes implemented; SQLite workflow integration passes, full PostgreSQL authenticated workflow remains untested.
- [x] Live `/health/live` and `/health/ready` passed while worker ran: PostgreSQL, Redis, Chroma memory, worker, and Docker sandbox checks all true.

## 2. Data and identity

- [x] PostgreSQL schema and Alembic migrations `0001`/`0002` applied to the existing empty `engineering_agent` database; 26 public tables and phase-one checkpoint/approval columns verified.
- [~] Live PostgreSQL connections, memory writes, health queries, and approval concurrency pass; complete project/task CRUD matrix is not live-tested.
- [~] Registration/login, PBKDF2 password hashes, HS256 access tokens, roles, authorization, admin user management and profile update implemented; API integration untested; refresh-token flow absent.
- [~] Provider secrets remain environment-only; task/prompt/memory redaction added. Full secret scanning is not claimed.

## 3. Product modules and workflows

- [~] Dashboard uses database-backed counts, task states and recent history; API not live-tested.
- [~] Project create/list/detail, safe file preview/list, metadata indexing, Git status and version snapshot APIs implemented; UI supports create/explore.
- [~] Task queue uses PostgreSQL claims/heartbeats; live manual TestRun was claimed by worker and executed in real Docker. Full agent task API workflow with Groq remains unrun.
- [~] LangGraph graph, checkpoint/resume and correction loop tests pass. Groq auth/model availability verified; no completion/code-generation call run.
- [x] Embedding abstraction selects local Chroma MiniLM when no remote embedding tuple is configured; remote OpenAI-compatible provider remains supported.
- [x] App memory factory persisted and semantically retrieved a user-scoped record across process/container restarts using real PostgreSQL, Chroma server and local MiniLM. Temporary record removed.
- [ ] Persistent working, episodic, semantic, and procedural memory with retrieval and feedback evaluation.
- [~] Generated changes remain approval-gated; direct PostgreSQL concurrency proved one approval application and one 409. Authenticated concurrency and forced DB rollback remain untested.
- [~] Git status, code diffs, snapshots/rollback and audit routes implemented; no Git repo currently exists for verification.
- [~] Docker-only test execution and results persisted; actual Docker worker test passed, but Compose worker deployment and full agent code-generation workflow remain untested.
- [~] Reports, admin audit, provider configuration read, service health, model-call/session views and admin users implemented; live API untested.

## 4. Safe execution and healthcare demo

- [x] Docker-only executor has no host fallback; safe copy/path checks, bounded output, process/container timeout and cleanup. Real worker test inspected network isolation, read-only root/input, non-root UID, dropped caps, no-new-privileges, CPU/memory/PID limits. Host could not create real symlinks.
- [x] Python sandbox image dependencies are pinned in `sandbox/Dockerfile.python` and `sandbox/requirements-python.lock`; Dockerfile copies sandbox build context. Node sandbox image/dependency provisioning is still incomplete.
- [x] Docker Compose source/YAML check confirms only the worker service mounts the Docker socket. Docker Compose deployment itself is unavailable and unverified.
- [x] Manual test API queues durable TestRun. Real PostgreSQL worker claimed a test, executed it in Docker and persisted `passed`; separate real timeout cleaned the container.
- [x] Fake CLI regression tests verify bounded output, resource arguments, cleanup after success/failure/timeout. Live container inspection also verified applied limits.
- [x] LangGraph checkpoints are persisted on task records and graph invocation resumes from saved next-node state. A two-process SQLite test simulates worker interruption, stale recovery, resume without repeating analysis, and completion.
- [x] Correction maximum is configurable with default 3; graph regression verifies a failed test triggers correction and rerun. It does not verify a live model or Docker-backed test.
- [x] Approval uses PostgreSQL row locking and unique decision constraint; concurrent direct calls yielded exactly one application and one HTTP 409. Filesystem retry/recovery unit tests pass.
- [~] Synthetic healthcare APIs/UI include patient/doctor CRUD, availability, duplicate protection, booking/cancel, owner/role authorization, audit and validation; DB integration blocked.
- [x] Seven explicitly defective synthetic examples and a detector test added; detector test passed.
- [x] Demo is labeled educational/synthetic and contains no clinical decision features.

## 5. Verification and delivery

- [x] Latest verification: `pytest -q` ran 38 passed, 1 skipped, 14 subtests passed; only symlink/junction creation is host-blocked. `compileall` passed.
- [~] Frontend production TypeScript/Vite/Nginx image build passed; Vitest/browser checks were not run.
- [ ] Full Groq task → worker correction → human approval API workflow not run.
- [~] Dockerfiles and Compose source authored; Python sandbox and frontend image builds passed. Compose CLI unavailable, so stack deployment is unverified.
- [~] Existing PostgreSQL/Redis reused; loopback Chroma service running on 8001 with persistent volume. API/worker were transiently started for health verification; no full application stack is running.
- [x] README and architecture, database, API, workflow, security, deployment and memory docs updated with Phase 2 evidence and limits.
- [x] Master-prompt implementation audit added with requirement evidence, test scope, security/architecture findings, blocked checks, and five prioritized follow-up tasks.

## Current progress

Phase 2 live checks completed where this host allowed. `.env` was not edited and no credentials were printed. PostgreSQL migration/auth, Redis app integration, Groq auth/model listing, Chroma persistence, PostgreSQL approval concurrency, real Docker worker execution/timeout/resource settings, live FastAPI readiness, and production frontend build passed. Docker Compose and browser E2E remain unverified; one real filesystem-link test is skipped due host restrictions. Latest backend suite: 38 passed, 1 skipped, 14 subtests passed. The Chroma test service runs at `127.0.0.1:8001` on `engineering_agent_chroma`; port 8000 is free for the API. See `IMPLEMENTATION_AUDIT.md`, `ENVIRONMENT_ASSESSMENT.md`, and module docs.

## Follow-on remediation progress (2026-12-18)

### Phase 1 — Agent execution reliability

- [x] Bounded transient-only Groq retry policy, safe diagnostics, malformed/empty response rejection, and structured generation validation implemented with mocked-provider regressions.
- [x] Graph stage outcomes distinguish failure, blocked, skipped and completion; test availability and approval gates are truthful.
- [x] Full backend suite after remediation: **54 passed, 1 skipped, 20 subtests passed**.
- [ ] Master-prompt live calculator acceptance through Groq, real Docker candidate testing, and resulting approval request: **not complete**. Groq generation reached the worker workflow, but the current Docker Engine named pipe is unavailable, so no sandbox result/approval was produced.

### Phase 2 — Approval and filesystem integrity

- [x] Durable approval operation state, idempotent application, startup recovery, and PostgreSQL locking/unique decisions are implemented.
- [x] SQLite recovery tests pass; previously recorded live PostgreSQL concurrency produced one application and one 409.
- [~] Process interruption between filesystem application and PostgreSQL finalization is covered by recovery simulation; forced process-kill and database fault injection against live PostgreSQL remain unverified.

### Phase 3 — Security hardening

- [x] Atomic administrator bootstrap, token revocation/logout, password/JWT input validation, cross-project access regressions, and filesystem no-follow protections are implemented.
- [~] Existing security regressions pass. Real Windows symlink/junction escape remains skipped because link creation is denied by this host; concurrent filesystem replacement is not live-race-tested.

### Phase 4 — Infrastructure reliability

- [x] Removed application-startup `Base.metadata.create_all`; PostgreSQL memory adapter now validates the Alembic-managed table and performs no runtime DDL.
- [x] `docker compose config --quiet` passed. Compose declares Docker socket only on the worker; worker claim, heartbeat, stale task/test requeue and shutdown code reviewed.
- [~] Docker Engine currently fails to connect at `npipe:////./pipe/dockerDesktopLinuxEngine`. Compose deployment, service-to-service health, graceful shutdown and current worker-container execution are blocked. Prior live Engine tests are historical evidence from the earlier environment session, not proof for current changes.
- [x] Backend suite: **54 passed, 1 skipped, 20 subtests passed**.

### Phase 5 — Frontend reliability

- [x] Replaced `latest` dependencies with exact versions already resolved in the v3 lockfile; lockfile regenerated offline; Dockerfile now runs `npm ci`.
- [x] Added component tests for login error handling/no session creation and successful login/token persistence/dashboard loading.
- [ ] Tests/build after these changes are **blocked/unverified**: local `npm ci` failed unlinking a Windows native Rolldown module (`EPERM`); offline isolated install lacks cached `xmlchars`; registry install did not complete. The prior Vite build and single test predate these latest frontend changes.
- [ ] Browser E2E, complete project/task/approval user journey, and frontend-to-running-backend verification remain unverified.

### Phase 6 — Memory, observability and product completeness

- [x] Reviewed PostgreSQL canonical memory, Chroma semantic retrieval, user-scoped search metadata, task retrieval events, restart-persistence evidence and synthetic healthcare separation.
- [~] Chroma and PostgreSQL restart persistence and user filtering passed in the earlier live integration session; this turn did not repeat those external-service checks.
- [ ] Memory deletion/expiration/deduplication and feedback-based measurable learning are not implemented. Do not describe memory storage alone as self-improvement.
- [~] Task stage/provider/model/status and safe diagnostics are persisted; performance measurements, LLM cost/token usage and a connected healthcare defect-correction flow remain incomplete.

### Current turn environment evidence

- [x] `.env` was not modified or printed. `docker compose config --quiet` returned 0.
- [x] Latest full backend test run: **54 passed, 1 skipped, 20 subtests passed in 22.07s**.
- [ ] Frontend npm test/build could not run after the attempted clean dependency install; see Phase 5 above.
- [ ] Docker Engine API is unavailable through the Docker Desktop named pipe in this session. Exact local verification commands are in `docs/DEPLOYMENT.md` and `execution.md`.

## Completion work update (2026-12-19)

### Architecture and workflow

- [x] Added modular `EngineeringOrchestrator` and `ExecutionManager`, typed workflow state, routing and checkpoint management; retained `app.agent.graph` as a compatibility import surface.
- [x] Split the workflow into seven explicit specialists: requirement analysis, repository analysis, planning, code generation, testing, code review, and documentation.
- [x] Added structured-output/path validation and fail-closed review behavior. Critical/high review findings, invalid output, missing required docs, or unavailable required review prevent owner approval. Owner approval still gates all project writes.
- [x] Added independent durable workflow observer cursor/worker, idempotent incident consumption, migration `0009`, and Compose observer service without Docker socket.
- [x] Updated frontend role display and live readiness indicator; tests cover both.
- [~] The complete self-improvement lifecycle is not implemented: evidence counts and incident capture exist, but there is no root-cause proposal evaluator, isolated repair workspace, regression-baseline promotion, versioned improvement rollout, or rollback lifecycle.
- [~] Product gaps remain in full frontend route coverage, cost/token/performance reporting, memory expiration/dedup/feedback, and healthcare defect-correction end-to-end flow.

### Verification (2026-12-19)

- [x] Full backend suite: **69 passed, 2 skipped, 20 subtests passed**. Skips include host-dependent symlink coverage and opt-in live Docker E2E.
- [x] Focused specialist/observer/checkpoint/API workflow suite: **23 passed, 10 subtests passed**.
- [x] Frontend Vitest: **2 passed**; TypeScript check and Vite production build passed.
- [x] Docker Engine 29.10.2 was reachable with escalated access; `docker compose config --quiet` passed. Compose services were not started; `docker compose ps --all` was empty. Existing Chroma container was left untouched.
- [x] Opt-in live workflow test completed successfully: synthetic project/task, worker claim, Docker sandbox, owner approval, apply, snapshot and rollback. It uses temporary SQLite and deterministic calculator data; it is not a live Groq/PostgreSQL production acceptance run.
- [~] Alembic migrations were not applied to PostgreSQL in this turn. SQLite cannot execute migration `0001` because it uses PostgreSQL JSONB; no live database schema was changed.
- [x] `.env` and existing workspace edits/data were preserved; no credential values were printed.
