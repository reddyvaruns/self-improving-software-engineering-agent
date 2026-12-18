from __future__ import annotations

import unittest

from sqlalchemy.engine import make_url

from app.memory.postgres import PostgresMemoryRepository


class PostgresMemoryDsnTests(unittest.TestCase):
    def test_driver_qualified_sqlalchemy_url_is_valid_for_psycopg(self):
        source = "postgresql+psycopg://memory-user:placeholder-secret@localhost:5432/memory_db?connect_timeout=3"
        normalized = make_url(PostgresMemoryRepository._psycopg_dsn(source))
        self.assertEqual(normalized.drivername, "postgresql")
        self.assertEqual(normalized.username, "memory-user")
        self.assertEqual(normalized.password, "placeholder-secret")
        self.assertEqual(normalized.database, "memory_db")
        self.assertEqual(normalized.query["connect_timeout"], "3")


if __name__ == "__main__":
    unittest.main()
