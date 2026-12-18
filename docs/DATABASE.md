# Database and migrations

PostgreSQL stores users/roles, projects, tasks/plans/results, agent events, approvals/decisions, test runs, audit rows, and synthetic healthcare patients/doctors/appointments. Foreign keys cascade project/task-owned rows where appropriate. Email is unique; project roots are unique; indexes support task status/history and audit history. Healthcare booking has a PostgreSQL partial unique index on `(doctor_id, starts_at)` while the appointment status is `booked`.

Structured memory is the existing `agent_memories` table: UUID primary key, type, text content, JSONB metadata, vector index state, and timestamps. Its UUID is also the Chroma record ID. No extension DDL exists in the migrations.

Apply schema with `python -m alembic upgrade head`. The initial migration creates application metadata and the structured memory table. Development startup also calls SQLAlchemy `create_all` as a bootstrap fallback; production deployments should apply migrations as part of release startup.

Postgres connection values come from existing `DATABASE_URL` and `POSTGRES_*` configuration. Raw provider credentials are never stored in relational provider records. The repository currently reads provider secrets from environment configuration. Back up PostgreSQL and the Chroma storage directory together; Postgres is canonical and the vector index can be rebuilt from indexed/pending memory rows.
