"""Persistent Chroma vector index. No PostgreSQL extension is required."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID

from .models import MemoryRecord
from .providers import EmbeddingProvider


class VectorHit(Protocol):
    id: UUID
    similarity: float


class ChromaVectorIndex:
    def __init__(self, persist_directory: str | Path, provider: EmbeddingProvider, *, collection_name: str = "agent_memories", server_url: str | None = None):
        try:
            import chromadb
        except ImportError as exc:
            raise RuntimeError("Install chromadb to use persistent semantic memory") from exc
        self.persist_directory: Path | None = None
        if server_url:
            parsed = urlsplit(server_url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise ValueError("CHROMA_SERVER_URL must be an HTTP(S) URL")
            client = chromadb.HttpClient(host=parsed.hostname, port=parsed.port or (443 if parsed.scheme == "https" else 8000), ssl=parsed.scheme == "https")
            self.server_url = server_url
        else:
            path = Path(persist_directory).expanduser().resolve()
            path.mkdir(parents=True, exist_ok=True)
            self.persist_directory = path
            client = chromadb.PersistentClient(path=str(path))
            self.server_url = None
        self._client = client
        self._collection = client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        self._provider = provider

    @classmethod
    def from_environment(cls, provider: EmbeddingProvider) -> ChromaVectorIndex:
        storage_root = Path(os.environ.get("STORAGE_ROOT", "storage")).expanduser()
        directory = Path(os.environ.get("CHROMA_PERSIST_DIRECTORY", str(storage_root / "chroma")))
        return cls(directory, provider, server_url=os.environ.get("CHROMA_SERVER_URL") or None)

    def health(self) -> bool:
        try:
            return bool(self._client.heartbeat())
        except Exception:
            return False

    def upsert(self, record: MemoryRecord) -> None:
        # The Chroma ID and metadata both carry the canonical PostgreSQL UUID.
        metadata = {"postgres_memory_id": str(record.id), "memory_type": record.memory_type}
        if isinstance(record.metadata.get("user_id"), str):
            metadata["user_id"] = record.metadata["user_id"]
        if isinstance(record.metadata.get("project_id"), str):
            metadata["project_id"] = record.metadata["project_id"]
        self._collection.upsert(
            ids=[str(record.id)],
            documents=[record.content],
            embeddings=self._provider.embed([record.content]),
            metadatas=[metadata],
        )

    def delete(self, record_ids: list[UUID]) -> None:
        if record_ids:
            self._collection.delete(ids=[str(record_id) for record_id in record_ids])

    def query(self, text: str, *, limit: int = 5, minimum_similarity: float = 0.0,
              user_id: str | None = None, project_id: str | None = None) -> list[tuple[UUID, float]]:
        if not text.strip() or limit < 1:
            return []
        query_args = {
            "query_embeddings": self._provider.embed([text]),
            "n_results": limit,
            "include": ["distances", "metadatas"],
        }
        filters = []
        if user_id is not None:
            filters.append({"user_id": user_id})
        if project_id is not None:
            filters.append({"project_id": project_id})
        if len(filters) == 1:
            query_args["where"] = filters[0]
        elif filters:
            query_args["where"] = {"$and": filters}
        result = self._collection.query(**query_args)
        ids = (result.get("ids") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        hits: list[tuple[UUID, float]] = []
        for raw_id, distance in zip(ids, distances):
            similarity = max(-1.0, min(1.0, 1.0 - float(distance)))
            if similarity >= minimum_similarity:
                hits.append((UUID(raw_id), similarity))
        return hits
