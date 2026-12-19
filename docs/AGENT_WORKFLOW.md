# Agent workflow

## Specialist gates and observer (2026-12-19)

The workflow delegates requirement analysis, repository analysis, planning, code generation, testing, code review, and documentation to explicit specialist modules. Structured outputs and candidate paths are validated. When changes require docs, documentation must be present before sandbox tests; review errors or critical/high findings fail closed. The task can request owner approval only after required tests, docs, and review succeed. Application continues to require the owning project user.

A separate observer worker reads durable task events from its persisted cursor and records deduplicated owner-scoped incidents. It is independent of the task worker and does not have the Docker socket. This observer and incident evidence are not an autonomous self-improvement lifecycle: proposal evaluation, repair isolation, regression baseline, promotion, versioning, and rollback remain open.

1. A user creates a task under an authorized project. Task and initial event persist before background execution begins.
2. LangGraph runs requirement analysis, planning, bounded repository inspection, code generation, sandbox tests, up to two correction rounds, review, and a final report.
3. Prior same-user/project memories are retrieved semantically and added to task context. Completed task lessons are saved as episodic memory when PostgreSQL, Chroma and the embedding provider are ready.
4. A configured Groq chat provider can produce structured plans and candidate files. If unavailable, the local fallback creates a small generic plan and explicitly does not generate code.
5. Candidate files are path/size validated and tested only in a no-network Docker container. If Docker or the image is unavailable, test status is recorded as unavailable.
6. Generated files are never automatically applied. A pending approval stores the candidate and diff. The project owner must approve; then a snapshot is saved before files are applied. Rejection leaves the project unchanged.
7. Task events, test results, decisions, and audits are persisted. WebSocket clients receive the task event timeline and final status.

Statuses include queued, running, awaiting approval, completed, failed and cancelled. Service-level cancellation is checked between graph nodes. Max correction count and sandbox resource limits are bounded.
