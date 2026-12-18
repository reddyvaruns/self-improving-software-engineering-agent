# Local deployment

The default `docker-compose.yml` runs the frontend, API, durable task worker and private ChromaDB server, while reusing PostgreSQL/Redis on the host. It publishes frontend and API on loopback only; database and Chroma ports are not published. Set `APP_DATABASE_HOST` and `APP_REDIS_HOST` for other reachable hostnames. The Compose environment maps the existing `.env` localhost URLs to `host.docker.internal` without editing `.env`. Chroma data lives in the dedicated `chroma_data` volume mounted at `/data`.

```powershell
docker compose up --build -d
docker compose ps
docker compose logs -f backend
```

Frontend: `http://localhost:5173`; backend: `http://localhost:8000`; OpenAPI: `http://localhost:8000/docs`. Ports can be changed with `FRONTEND_PORT` and `APP_PORT` in `.env`.

If existing PostgreSQL/Redis are not available, explicitly add private local fallback services:

```powershell
docker compose -f docker-compose.yml -f docker-compose.local-infra.yml up --build -d
```

PostgreSQL and Redis containers have persistent named volumes and no host port mappings. The worker's Docker sandbox needs `/var/run/docker.sock`; configure `DOCKER_GID` for the host socket group. That socket grants broad daemon control, so restrict this Compose stack to a trusted local user. The API process does not receive the socket. Docker image builds require package/image registry access.

Stop with `docker compose down` (or the same `-f` pair used at startup). Volumes persist; `down -v` deletes data. PostgreSQL backups should be made with `pg_dump`; back up the `chroma_data` volume along with the database. `/health/live` verifies process liveness; `/health/ready` checks PostgreSQL, Redis, recent worker heartbeat and memory service health, and reports worker sandbox status.

Phase 2 verified the Docker Engine through Docker Desktop's Windows named pipe using an official temporary CLI; Docker Compose remains unavailable. PostgreSQL and Redis were reused. A loopback-only Chroma 1.5.3 service is running on `127.0.0.1:8001` with the dedicated `engineering_agent_chroma` volume, leaving the app's default host API port 8000 free. For direct host processes, set `CHROMA_SERVER_URL=http://127.0.0.1:8001` in the process environment; `.env` remains unchanged. The app and worker passed readiness checks with PostgreSQL, Redis, Chroma, local embeddings, and sandbox enabled. The Compose stack itself was not started or verified; it uses its private `chromadb:8000` endpoint and its documented commands remain unverified.
