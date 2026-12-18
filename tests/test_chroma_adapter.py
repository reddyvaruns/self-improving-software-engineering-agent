from __future__ import annotations

import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from app.memory.chroma import ChromaVectorIndex
from app.memory.models import MemoryRecord


class FakeCollection:
    def __init__(self):
        self.upserted = None
        self.query_args = None

    def upsert(self, **kwargs):
        self.upserted = kwargs

    def query(self, **kwargs):
        self.query_args = kwargs
        return {"ids": [[self.upserted["ids"][0]]], "distances": [[0.1]], "metadatas": [self.upserted["metadatas"]]}


class FakeClient:
    def __init__(self):
        self.collection = FakeCollection()

    def get_or_create_collection(self, **_kwargs):
        return self.collection

    def heartbeat(self):
        return 1


class FixedEmbeddingProvider:
    def embed(self, texts):
        return [[0.1, 0.2] for _ in texts]


class ChromaAdapterTests(unittest.TestCase):
    def test_user_scope_and_postgres_link_are_written_into_chroma_metadata(self):
        fake_client = FakeClient()
        fake_module = SimpleNamespace(HttpClient=lambda **_kwargs: fake_client)
        with patch.dict(sys.modules, {"chromadb": fake_module}):
            index = ChromaVectorIndex("unused", FixedEmbeddingProvider(), server_url="http://chroma:8000")
            record_id = uuid4()
            record = MemoryRecord(record_id, "episodic", "lesson", {"user_id": "owner-1", "project_id": "project-1"})
            index.upsert(record)
            hits = index.query("lesson", user_id="owner-1")

        self.assertEqual(fake_client.collection.upserted["metadatas"], [{
            "postgres_memory_id": str(record_id), "memory_type": "episodic",
            "user_id": "owner-1", "project_id": "project-1",
        }])
        self.assertEqual(fake_client.collection.query_args["where"], {"user_id": "owner-1"})
        self.assertEqual(hits, [(record_id, 0.9)])


if __name__ == "__main__":
    unittest.main()
