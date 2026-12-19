# API guide

FastAPI serves OpenAPI at `/docs`, ReDoc at `/redoc`, and the versioned application API under `/api/v1`.

## Authentication

`POST /api/v1/auth/register` creates a standard user; registration order grants no special permissions. `POST /auth/login` returns an HS256 bearer token; `GET /auth/me` returns the signed-in user. Send `Authorization: Bearer <access_token>` on protected requests. Tokens expire according to `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`.

## Main resources

| Resource | Operations |
| --- | --- |
| `/dashboard` | Current user's database-backed project/task counts and recent tasks |
| `/projects` | Paginated owner-only project list and create; project detail, update, and delete |
| `/projects/{id}/repository/files` | Safe file listing; `/repository/file?path=...` previews UTF-8 text |
| `/projects/{id}/tasks` | Create a task or list project tasks |
| `/tasks/{id}` | Read task state; `/events`, `/report`, `/tests`, `/cancel` |
| `/tasks/{id}/stream` | WebSocket timeline; send `{"access_token":"..."}` as first frame |
| `/approvals` | List requests for the signed-in user's projects; owner decides with `/approvals/{id}/decision` |
| `/projects/{id}/versions` | List snapshots; project owner can roll back with `/versions/{version}/rollback` |
| `/memory` and `/memory/search` | Save and semantically retrieve the current user's memories |
| `/analytics/performance`, `/audit` | Persisted task/test metrics and audit events scoped to the signed-in user |
| `/healthcare/*` | Synthetic-only patient, doctor, availability, booking and cancellation APIs |
| `/settings/provider` | Provider name/model and a boolean indicating key presence; never returns key |

Errors use HTTP status codes and FastAPI validation detail. The request middleware adds `X-Request-ID`; internal errors return a generic message and request ID. Pagination uses `limit`/`offset` where provided. See generated OpenAPI for exact field schemas.

## Internal Forge improvement workspace

All `/api/v1/improvements/*` routes require a bearer token. Read endpoints return redacted evidence aggregates, root-cause reports, benchmark results, candidate key hashes, version metadata, and deployment history; they never return candidate prompt/config contents, raw workflow messages, provider credentials, or project repository data.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/improvements/overview` | Evidence patterns, proposal states, active/version metadata, deployment history, and `can_approve` |
| GET | `/improvements/incidents` | Redacted persisted incidents with opaque evidence references |
| GET | `/improvements/proposals` | Proposal details without candidate content |
| POST | `/improvements/scan` | Evaluate eligible recurrence and generate/evaluate an isolated candidate |
| POST | `/improvements/proposals/{id}/decision` | Approve/reject with `{ "decision": "approved|rejected", "note": "..." }` |
| POST | `/improvements/proposals/{id}/deploy` | Activate only a human-approved, benchmark-passing immutable version |
| POST | `/improvements/deployments/{id}/rollback` | Restore the deployment's previous approved version |
| GET | `/improvements/versions` | Immutable internal Forge versions; snapshots are omitted |
| GET | `/improvements/deployments` | Deployment and rollback journal |

`POST /improvements/scan`, decisions, deploy, and rollback require the authenticated account ID or email to appear in comma-separated `FORGE_IMPROVEMENT_APPROVER_IDS`. With an unset/empty allowlist, those operations return 503 and the frontend disables controls. Registration does not grant this permission. Proposal states follow `detected → evaluating → proposed → awaiting_approval → approved → deployed`, with `rejected`, `failed`, and `rolled_back` states as applicable.
