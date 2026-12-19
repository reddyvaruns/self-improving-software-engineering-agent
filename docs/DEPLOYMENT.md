# Local deployment

## Current verification (2026-12-19)

`docker compose config --quiet` passed with Docker Compose 5.8.1 and Docker Engine 29.10.2 reachable in the earlier environment check. The stack was not started; no Compose service-level health or shutdown claim is made. PostgreSQL 19 migrations `0009`–`0011` have since applied successfully, and an authenticated read-only improvement API request passed. The Compose configuration includes the independent observer service, which does not mount the Docker socket; only the worker requires it.

The current additive schema head is `0011_model_usage_metrics`; migration `0010` adds the internal Forge improvement workspace and `0011` adds provider-reported token/cost fields. PostgreSQL 19 migration to head succeeded in this workspace. Set `FORGE_IMPROVEMENT_APPROVER_IDS` in the backend environment to comma-separated account IDs or emails to enable proposal review/deployment controls. An empty/unset value leaves promotion disabled. Do not grant a privileged application role to enable it.

The default `docker-compose.yml` runs the frontend, API, durable task worker and private ChromaDB server, while reusing PostgreSQL/Redis on the host. It publishes frontend and API on loopback only; database and Chroma ports are not published. Set `APP_DATABASE_HOST` and `APP_REDIS_HOST` for other reachable hostnames. The Compose environment maps the existing `.env` localhost URLs to `host.docker.internal` without editing `.env`. Chroma data lives in the dedicated `chroma_data` volume mounted at `/data`.

```powershell
docker compose up --build -d
docker compose ps
docker compose logs -f backend
```

Frontend: `http://localhost:5173`; backend: `http://localhost:8000`; OpenAPI: `http://localhost:8000/docs`. Ports can be changed with `FRONTEND_PORT` and `APP_PORT` in `.env`.

Before starting an existing database with this version, back it up and apply additive migrations with `python -m alembic upgrade head`. Migrations preserve existing account, project, and task rows; the new improvement tables are separate from user-project version snapshots.

If existing PostgreSQL/Redis are not available, explicitly add private local fallback services:

```powershell
docker compose -f docker-compose.yml -f docker-compose.local-infra.yml up --build -d
```

PostgreSQL and Redis containers have persistent named volumes and no host port mappings. The worker's Docker sandbox needs `/var/run/docker.sock`; configure `DOCKER_GID` for the host socket group. That socket grants broad daemon control, so restrict this Compose stack to a trusted local user. The API process does not receive the socket. Docker image builds require package/image registry access.

Stop with `docker compose down` (or the same `-f` pair used at startup). Volumes persist; `down -v` deletes data. PostgreSQL backups should be made with `pg_dump`; back up the `chroma_data` volume along with the database. `/health/live` verifies process liveness; `/health/ready` checks PostgreSQL, Redis, recent worker heartbeat and memory service health, and reports worker sandbox status.

Phase 2 verified the Docker Engine through Docker Desktop's Windows named pipe using an official temporary CLI; Docker Compose remains unavailable. PostgreSQL and Redis were reused. A loopback-only Chroma 1.5.3 service is running on `127.0.0.1:8001` with the dedicated `engineering_agent_chroma` volume, leaving the app's default host API port 8000 free. For direct host processes, set `CHROMA_SERVER_URL=http://127.0.0.1:8001` in the process environment; `.env` remains unchanged. The app and worker passed readiness checks with PostgreSQL, Redis, Chroma, local embeddings, and sandbox enabled. The Compose stack itself was not started or verified; it uses its private `chromadb:8000` endpoint and its documented commands remain unverified.

In the remediation follow-up, `docker compose config --quiet` parsed the deployment file successfully, but `docker info` could not connect to the current Docker Desktop Linux Engine pipe (`npipe:////./pipe/dockerDesktopLinuxEngine`). Container startup, service health, shutdown, and worker-only socket access in a running Compose deployment therefore remain unverified in this session. In source configuration, the worker is the only service with a Docker socket volume.
