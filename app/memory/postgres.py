"""PostgreSQL persistence for canonical memory records; does not use pgvector."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy.engine import make_url

from ..config import settings
from .models import MemoryRecord


class MemoryRepository(Protocol):
    def initialize(self) -> None: ...
    def create_pending(self, memory_type: str, content: str, metadata: dict[str, Any]) -> MemoryRecord: ...
    def mark_indexed(self, record_id: UUID) -> None: ...
    def get_many(self, record_ids: list[UUID]) -> list[MemoryRecord]: ...
    def pending(self, limit: int = 100) -> list[MemoryRecord]: ...


class PostgresMemoryRepository:
    """Stores authoritative memory content and vector-index state in PostgreSQL."""

    def __init__(self, dsn: str | None = None, *, connect: Callable[..., Any] | None = None):
        self._dsn = self._psycopg_dsn(dsn or settings.database_url)
        self._connect = connect

    @staticmethod
    def _psycopg_dsn(value: str) -> str:
        """Convert SQLAlchemy's driver-qualified URL to a libpq-compatible URI."""
        url = make_url(value)
        if url.drivername in {"postgres", "postgresql+psycopg", "postgresql+psycopg2"}:
            url = url.set(drivername="postgresql")
        return url.render_as_string(hide_password=False)

    def _connection(self):
        if self._connect is not None:
            return self._connect(self._dsn)
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError("Install psycopg[binary] to use PostgreSQL memory") from exc
        return psycopg.connect(self._dsn, row_factory=dict_row)

    def initialize(self) -> None:
        # Structured memory remains in PostgreSQL; vector search is delegated to Chroma.
        with self._connection() as conn, conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS agent_memories (
                    id UUID PRIMARY KEY,
                    memory_type TEXT NOT NULL,
                    content TEXT NOT NULL,
                    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                    vector_status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (vector_status IN ('pending', 'indexed')),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS ix_agent_memories_type_created ON agent_memories (memory_type, created_at DESC)")

    def create_pending(self, memory_type: str, content: str, metadata: dict[str, Any]) -> MemoryRecord:
        record_id = uuid4()
        with self._connection() as conn, conn.cursor() as cur:
            cur.execute("""
                INSERT INTO agent_memories (id, memory_type, content, metadata)
                VALUES (%s, %s, %s, %s::jsonb)
                RETURNING id, memory_type, content, metadata, created_at, vector_status
            """, (record_id, memory_type, content, json.dumps(metadata)))
            row = cur.fetchone()
        return self._record(row)

    def mark_indexed(self, record_id: UUID) -> None:
        with self._connection() as conn, conn.cursor() as cur:
            cur.execute("UPDATE agent_memories SET vector_status = 'indexed', updated_at = now() WHERE id = %s", (record_id,))
            if cur.rowcount != 1:
                raise LookupError(f"Memory record {record_id} does not exist")

    def get_many(self, record_ids: list[UUID]) -> list[MemoryRecord]:
        if not record_ids:
            return []
        with self._connection() as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT id, memory_type, content, metadata, created_at, vector_status
                FROM agent_memories WHERE id = ANY(%s)
            """, (record_ids,))
            rows = cur.fetchall()
        by_id = {record.id: record for record in (self._record(row) for row in rows)}
        return [by_id[record_id] for record_id in record_ids if record_id in by_id]

    def pending(self, limit: int = 100) -> list[MemoryRecord]:
        with self._connection() as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT id, memory_type, content, metadata, created_at, vector_status
                FROM agent_memories WHERE vector_status = 'pending'
                ORDER BY created_at LIMIT %s
            """, (limit,))
            rows = cur.fetchall()
        return [self._record(row) for row in rows]

    @staticmethod
    def _record(row: Any) -> MemoryRecord:
        if isinstance(row, dict):
            values = row
        else:
            values = dict(zip(("id", "memory_type", "content", "metadata", "created_at", "vector_status"), row))
        metadata = values["metadata"]
        if isinstance(metadata, str):
            metadata = json.loads(metadata)
        return MemoryRecord(
            id=UUID(str(values["id"])),
            memory_type=values["memory_type"],
            content=values["content"],
            metadata=metadata or {},
            created_at=values.get("created_at"),
            vector_status=values["vector_status"],
        )
