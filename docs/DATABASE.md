# Database and migrations

PostgreSQL stores users/roles, projects, tasks/plans/results, agent events, approvals/decisions, test runs, audit rows, and synthetic healthcare patients/doctors/appointments. Foreign keys cascade project/task-owned rows where appropriate. Email is unique; project roots are unique; indexes support task status/history and audit history. Healthcare booking has a PostgreSQL partial unique index on `(doctor_id, starts_at)` while the appointment status is `booked`.

Structured memory is the existing `agent_memories` table: UUID primary key, type, text content, JSONB metadata, vector index state, and timestamps. Its UUID is also the Chroma record ID. No extension DDL exists in the migrations.

Apply schema with `python -m alembic upgrade head`. Migrations are the sole schema authority, including the structured memory table; API startup validates database connectivity and seeds role data but does not call SQLAlchemy `create_all` or create tables. The memory adapter validates the migrated `agent_memories` table and does not issue DDL.

Migration `0006_owner_permissions` normalizes legacy admin/reviewer role labels to the standard engineer role without deleting user or project records, adds account update timestamps and supports per-user synthetic doctor records. Migration `0007_scoped_audit` adds nullable project/task references to new audit entries while keeping older rows. Migration `0008_agent_incidents` adds redacted owner-scoped workflow failure observations. Back up PostgreSQL before applying migrations to an existing deployment.

Postgres connection values come from existing `DATABASE_URL` and `POSTGRES_*` configuration. Raw provider credentials are never stored in relational provider records. The repository currently reads provider secrets from environment configuration. Back up PostgreSQL and the Chroma storage directory together; Postgres is canonical and the vector index can be rebuilt from indexed/pending memory rows.
