from __future__ import annotations

import unittest
from uuid import uuid4

from app.memory.models import MemoryRecord
from app.memory.service import MemoryService


class InMemoryRepository:
    def __init__(self):
        self.records = {}

    def initialize(self):
        pass

    def create_pending(self, memory_type, content, metadata):
        record = MemoryRecord(uuid4(), memory_type, content, metadata)
        self.records[record.id] = record
        return record

    def mark_indexed(self, record_id):
        record = self.records[record_id]
        self.records[record_id] = MemoryRecord(**{**record.__dict__, "vector_status": "indexed"})

    def get_many(self, record_ids):
        return [self.records[item] for item in record_ids if item in self.records]

    def pending(self, limit=100):
        return [r for r in self.records.values() if r.vector_status == "pending"][:limit]


class PersistentFakeVectorIndex:
    """Contract fake for service tests; this is not a Chroma persistence test."""

    def __init__(self):
        self.documents = {}

    def upsert(self, record):
        self.documents[record.id] = record

    def query(self, text, *, limit=5, minimum_similarity=0.0, user_id=None):
        hits = [(item, 0.91) for item, record in self.documents.items()
                if "appointment" in text.lower()
                and (user_id is None or record.metadata.get("user_id") == user_id)]
        return hits[:limit]


class MemoryServiceTests(unittest.TestCase):
    def setUp(self):
        self.repository = InMemoryRepository()
        self.index = PersistentFakeVectorIndex()
        self.service = MemoryService(self.repository, self.index)

    def test_memory_is_linked_to_canonical_postgres_id(self):
        record = self.service.remember("episodic", "Appointment slots must be unique.", {"project": "demo"})
        self.assertEqual(self.index.documents[record.id].id, record.id)
        self.assertEqual(self.repository.records[record.id].vector_status, "indexed")

    def test_semantic_hits_resolve_to_structured_records(self):
        record = self.service.remember("semantic", "Appointment slot constraint", {"source": "review"})
        results = self.service.search("appointment availability", limit=3)
        self.assertEqual(results[0].record.id, record.id)
        self.assertGreater(results[0].similarity, 0.9)

    def test_pending_record_is_reindexed_after_interruption(self):
        record = self.repository.create_pending("episodic", "retry this", {})
        self.assertEqual(self.service.recover_pending_vectors(), 1)
        self.assertIn(record.id, self.index.documents)
        self.assertEqual(self.repository.records[record.id].vector_status, "indexed")

    def test_search_can_be_scoped_to_a_single_users_memories(self):
        own = self.service.remember("episodic", "Appointment notes for user one", {"user_id": "user-1"})
        self.service.remember("episodic", "Appointment notes for user two", {"user_id": "user-2"})
        results = self.service.search("appointment", user_id="user-1")
        self.assertEqual([row.record.id for row in results], [own.id])


if __name__ == "__main__":
    unittest.main()
