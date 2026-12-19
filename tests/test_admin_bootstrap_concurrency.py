from __future__ import annotations

import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.api.routes import register
from app.db import Base
from app.models import Role, User
from app.schemas import Registration


class StandardAccountRegistrationTests(unittest.TestCase):
    def test_concurrent_registration_gives_every_account_standard_permissions(self):
        with tempfile.TemporaryDirectory(prefix="standard-registration-") as temporary:
            engine = create_engine(f"sqlite:///{(Path(temporary) / 'test.sqlite').as_posix()}",
                                   connect_args={"timeout": 15})
            Base.metadata.create_all(engine)
            sessions = sessionmaker(bind=engine, expire_on_commit=False)
            with sessions() as db:
                db.add_all([Role(name="admin", description="Admin"),
                            Role(name="engineer", description="Engineer"),
                            Role(name="reviewer", description="Reviewer")])
                db.commit()
            barrier = threading.Barrier(2)

            def create(email: str):
                barrier.wait(timeout=5)
                with sessions() as db:
                    return register(Registration(email=email, full_name="Concurrent User",
                                                 password="long-concurrent-password-123"), db).role

            with ThreadPoolExecutor(max_workers=2) as pool:
                roles = list(pool.map(create, ("first@example.invalid", "second@example.invalid")))
            self.assertEqual(roles, ["engineer", "engineer"])
            with sessions() as db:
                self.assertEqual(db.scalar(select(User.role).where(User.role == "admin")), None)
                self.assertEqual(db.query(User).count(), 2)
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
