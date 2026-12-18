# Agent workflow

1. A user creates a task under an authorized project. Task and initial event persist before background execution begins.
2. LangGraph runs requirement analysis, planning, bounded repository inspection, code generation, sandbox tests, up to two correction rounds, review, and a final report.
3. Prior same-user/project memories are retrieved semantically and added to task context. Completed task lessons are saved as episodic memory when PostgreSQL, Chroma and the embedding provider are ready.
4. A configured Groq chat provider can produce structured plans and candidate files. If unavailable, the local fallback creates a small generic plan and explicitly does not generate code.
5. Candidate files are path/size validated and tested only in a no-network Docker container. If Docker or the image is unavailable, test status is recorded as unavailable.
6. Generated files are never automatically applied. A pending approval stores the candidate and diff. A reviewer/admin must approve; then a snapshot is saved before files are applied. Rejection leaves the project unchanged.
7. Task events, test results, decisions, and audits are persisted. WebSocket clients receive the task event timeline and final status.

Statuses include queued, running, awaiting approval, completed, failed and cancelled. Service-level cancellation is checked between graph nodes. Max correction count and sandbox resource limits are bounded.
