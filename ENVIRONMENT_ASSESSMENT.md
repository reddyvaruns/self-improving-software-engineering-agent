# Environment assessment

Inspected and rechecked on 2026-12-18 from the project workspace.

## Repository contents

- `.env` (existing; preserved)
- `.gitignore` (existing; preserved)
- `.venv/` contains Python 3.13.4 and the packages declared by `requirements.txt`.
- Application modules, frontend source, migrations, tests, dependency manifests, Dockerfiles/Compose files, and docs have since been authored in this workspace.
- Git reports that this directory is not a repository, so there is no existing commit history or status to preserve.

## Service and tool checks

| Component | Configured/available | Verification |
| --- | --- | --- |
| PostgreSQL | Configured at `localhost:5432` | Authenticated successfully to `engineering_agent`; PostgreSQL server version 19. Alembic upgraded empty schema to `0002_execution_reliability`; 26 public tables verified. |
| pgvector | Not available | `pg_available_extensions` reported no `vector` extension entry. No `CREATE EXTENSION` was attempted. |
| Redis | Configured at `localhost:6379` | Reused existing Docker `redis:7` container; PING, application Pub/Sub, and disposable login rate-limit key passed. |
| Docker CLI | Not on PATH | Official Docker CLI 29.10.2 was extracted to OS temp and connected through Docker Desktop's Windows named pipe. No system-wide CLI install. |
| Docker Desktop / Engine | Available | Docker Engine 29.10.2, API 1.57, Linux engine. Real sandbox build, worker execution, timeout, resource inspect, and cleanup passed. |
| Docker Compose | Unavailable | `docker compose` returned unknown command; no Compose stack was started. |
| PostgreSQL CLI | Unavailable | `psql` was not found. |
| Redis CLI | Unavailable | `redis-cli` was not found. |
| Python | Available | Python 3.13.4; `requirements.txt` installed into the project virtual environment. |
| Node.js | Available | Node 24.24.0. |
| npm / npx / TypeScript / Vite commands | Unavailable on host | `npm`, `npx`, `tsc`, and `vite` were not found; frontend production build passed through the existing Dockerfile, while Vitest/browser checks were not run. |
| Python package index | Available with approved host access | Full backend requirements installed in `.venv`; Tokenizers 1.x compatibility bound added for Chroma ONNX. |
| ChromaDB | Running | Chroma 1.5.3 container on `127.0.0.1:8001`, persistent volume `engineering_agent_chroma`; port 8000 remains free for API. App factory persistence survived app-process and Chroma-container restart. |
| Embeddings | No remote `EMBEDDING_*` tuple in `.env` | App uses Chroma local all-MiniLM-L6-v2 ONNX provider; 384-dimensional embeddings passed live semantic retrieval. `.env` remains unchanged. |
| Groq API | Verified | Authenticated model-list request returned HTTP 200 and the configured model was available. No key or response body printed; no model completion was run. |

## Latest environment validation

- Parsed 66 assignments from the existing `.env`; no malformed or duplicate assignments were found.
- Required application/provider/database/storage settings were present. Integer, boolean, and database/Redis URL-format checks passed. Secret values were not printed.
- PostgreSQL `5432` and Redis `6379` were reachable and authenticated. Chroma now binds only loopback `8001`; API port `8000` was confirmed free after remapping. Frontend `5173` was not started.
- Existing signing-secret configuration is below the 32-character production guidance; development startup logs a warning without printing the value. Production startup rejects a short signing secret.
- The existing `.env` was not edited; process-specific `CHROMA_SERVER_URL` overrides were used only during integration tests. Its values are not reproduced here.

## Environment variable names

Names below were read from `.env`; values were deliberately not displayed. No matching process-level variables were present for database, Redis, Docker, frontend, or LLM configuration.

`APP_NAME`, `APP_ENV`, `DEBUG`, `APP_SECRET_KEY`, `APP_HOST`, `APP_PORT`, `FRONTEND_PORT`, `TIMEZONE`, `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_TEMPERATURE`, `LLM_MAX_TOKENS`, `LLM_TIMEOUT`, `DATABASE_URL`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, `REDIS_URL`, `VECTOR_STORE`, `MEMORY_ENABLED`, `MEMORY_TOP_K`, `MEMORY_SIMILARITY_THRESHOLD`, `MEMORY_MAX_RESULTS`, `MEMORY_AUTO_SAVE`, `AGENT_MAX_ITERATIONS`, `AGENT_TIMEOUT`, `AGENT_AUTO_RETRY`, `AGENT_HUMAN_APPROVAL`, `AGENT_MAX_PARALLEL_TASKS`, `SANDBOX_ENABLED`, `SANDBOX_RUNTIME`, `SANDBOX_TIMEOUT`, `SANDBOX_MEMORY_LIMIT`, `SANDBOX_CPU_LIMIT`, `SANDBOX_NETWORK_ENABLED`, `SANDBOX_MAX_OUTPUT_SIZE`, `ENABLE_PYTEST`, `ENABLE_RUFF`, `ENABLE_MYPY`, `ENABLE_BANDIT`, `ENABLE_SEMGREP`, `ENABLE_COVERAGE`, `STORAGE_ROOT`, `PROJECTS_DIR`, `UPLOADS_DIR`, `REPORTS_DIR`, `LOGS_DIR`, `MAX_UPLOAD_SIZE_MB`, `JWT_SECRET_KEY`, `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`, `JWT_REFRESH_TOKEN_EXPIRE_DAYS`, `PASSWORD_HASH_ALGORITHM`, `VITE_API_BASE_URL`, `VITE_WS_URL`, `GIT_ENABLED`, `GIT_AUTO_COMMIT`, `GIT_AUTO_PUSH`, `LOG_LEVEL`, `ENABLE_AUDIT_LOGS`, `ENABLE_METRICS`, `HEALTHCARE_DEMO_ENABLED`, `USE_SYNTHETIC_PATIENT_DATA`, `REAL_PATIENT_DATA_ENABLED`.

## Remaining environment limitations

1. Docker Compose is not installed, so the Compose deployment, service DNS, healthchecks, volume wiring, and shutdown have not been exercised.
2. npm is not on PATH. The frontend production build passed through the existing Dockerfile, but Vitest, browser integration, and local npm scripts were not run.
3. Windows host policy prevented creating a real symlink/junction; repeat the link escape regression on a host with that permission.
4. No full Groq-backed code-generation task or authenticated PostgreSQL API workflow was run. Groq auth/model listing itself passed.
5. This workspace has no `.git` metadata. `.env` remains unchanged and all credential values remain undisplayed.
