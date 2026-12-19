"""Coordinates durable PostgreSQL records with the Chroma semantic index."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from .models import MemoryRecord, MemorySearchResult
from .postgres import MemoryRepository
from .chroma import ChromaVectorIndex


class MemoryService:
    def __init__(self, repository: MemoryRepository, vector_index: ChromaVectorIndex, *, minimum_similarity: float = 0.25):
        if not -1.0 <= minimum_similarity <= 1.0:
            raise ValueError("minimum_similarity must be between -1 and 1")
        self.repository = repository
        self.vector_index = vector_index
        self.minimum_similarity = minimum_similarity

    def health(self) -> bool:
        return self.vector_index.health()

    def remember(self, memory_type: str, content: str, metadata: dict[str, Any] | None = None) -> MemoryRecord:
        if not memory_type.strip() or not content.strip():
            raise ValueError("memory_type and content are required")
        record = self.repository.create_pending(memory_type.strip(), content.strip(), metadata or {})
        self.vector_index.upsert(record)
        self.repository.mark_indexed(record.id)
        return MemoryRecord(**{**record.__dict__, "vector_status": "indexed"})

    def search(self, query: str, *, limit: int = 5, user_id: str | None = None,
               project_id: str | None = None) -> list[MemorySearchResult]:
        hits = self.vector_index.query(query, limit=limit, minimum_similarity=self.minimum_similarity,
                                       user_id=user_id, project_id=project_id)
        records = self.repository.get_many([record_id for record_id, _ in hits])
        by_id = {record.id: record for record in records
                 if (user_id is None or record.metadata.get("user_id") == user_id)
                 and (project_id is None or record.metadata.get("project_id") == project_id)}
        return [
            MemorySearchResult(record=by_id[record_id], similarity=score)
            for record_id, score in hits
            if record_id in by_id
        ]

    def delete_project(self, user_id: str, project_id: str) -> int:
        """Delete canonical records first, then remove their now-unresolvable vector IDs."""
        record_ids = self.repository.delete_project(user_id, project_id)
        self.vector_index.delete(record_ids)
        return len(record_ids)

    def recover_pending_vectors(self, *, limit: int = 100) -> int:
        """Retry records committed before an interrupted vector-index operation."""
        recovered = 0
        for record in self.repository.pending(limit=limit):
            self.vector_index.upsert(record)
            self.repository.mark_indexed(record.id)
            recovered += 1
        return recovered
