from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class MemoryRecord:
    id: UUID
    memory_type: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None
    vector_status: str = "pending"


@dataclass(frozen=True)
class MemorySearchResult:
    record: MemoryRecord
    similarity: float
