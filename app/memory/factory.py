"""Memory subsystem assembly for application startup."""

from __future__ import annotations

import os

from .chroma import ChromaVectorIndex
from .postgres import PostgresMemoryRepository
from .providers import embedding_provider_from_environment
from .service import MemoryService


def build_memory_service(*, recover_pending: bool = True) -> MemoryService:
    """Build configured adapters and optionally reconcile interrupted writes."""
    provider = embedding_provider_from_environment()
    repository = PostgresMemoryRepository()
    repository.initialize()
    vector_index = ChromaVectorIndex.from_environment(provider)
    service = MemoryService(
        repository,
        vector_index,
        minimum_similarity=float(os.environ.get("MEMORY_SIMILARITY_THRESHOLD", "0.25")),
    )
    if recover_pending:
        service.recover_pending_vectors()
    return service
