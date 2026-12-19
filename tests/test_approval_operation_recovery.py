from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import (ApprovalDecision, ApprovalOperation, ApprovalRequest, CodeVersion,
                        Project, Role, Task, User)
from app.repository import apply_approved_files
import app.approval_operations as operations


class ApprovalOperationRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="approval-operation-")
        self.root = Path(self.temporary.name)
        self.project_root = self.root / "project"
        self.project_root.mkdir()
        (self.project_root / "existing.py").write_text("before\n", encoding="utf-8")
        self.engine = create_engine(f"sqlite:///{(self.root / 'test.sqlite').as_posix()}")
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.factories = (
            __import__("unittest.mock", fromlist=["patch"]).patch.object(operations, "SessionLocal", self.sessions),
            __import__("unittest.mock", fromlist=["patch"]).patch.object(
                operations, "settings", SimpleNamespace(storage_root=self.root / "storage")),
        )
        for factory in self.factories:
            factory.start()
        self.addCleanup(self._cleanup)
        with self.sessions() as db:
            db.add_all([Role(name="admin", description="Admin"), Role(name="reviewer", description="Reviewer"),
                        Role(name="engineer", description="Engineer")])
            db.flush()
            self.user = User(email="owner@example.invalid", full_name="Owner", password_hash="unused", role="engineer")
            self.reviewer = User(email="reviewer@example.invalid", full_name="Reviewer", password_hash="unused", role="reviewer")
            db.add_all([self.user, self.reviewer]); db.flush()
            self.project = Project(owner_id=self.user.id, name="Project", description="", root_path=str(self.project_root))
            db.add(self.project); db.flush()
            self.task = Task(project_id=self.project.id, created_by=self.user.id, title="Change", description="test",
                             status="awaiting_approval", result="Candidate tests passed.")
            db.add(self.task); db.flush()
            self.approval = ApprovalRequest(task_id=self.task.id, requested_by=self.user.id,
                action="apply_code_changes", details={"files":{"existing.py":"after\n", "new.py":"created\n"},
                    "diff":"diff", "tests":{"available":True,"passed":True,"status":"passed"}})
            db.add(self.approval); db.flush()
            self.operation = ApprovalOperation(approval_id=self.approval.id, reviewer_id=self.reviewer.id,
                state="prepared", snapshot_name=f"approval-{self.approval.id}", decision_note="reviewed")
            db.add(self.operation); db.commit()
            self.approval_id = self.approval.id
            self.task_id = self.task.id

    def _cleanup(self):
        for factory in self.factories:
            factory.stop()
        self.engine.dispose()
        self.temporary.cleanup()

    def test_prepared_operation_is_replayed_and_finalized_after_restart(self):
        self.assertEqual(operations.recover_pending_approval_operations(), 1)
        self.assertEqual((self.project_root / "existing.py").read_text(encoding="utf-8"), "after\n")
        self.assertEqual((self.project_root / "new.py").read_text(encoding="utf-8"), "created\n")
        with self.sessions() as db:
            approval = db.get(ApprovalRequest, self.approval_id)
            task = db.get(Task, self.task_id)
            operation = db.scalar(select(ApprovalOperation).where(ApprovalOperation.approval_id == self.approval_id))
            self.assertEqual((approval.decision, task.status, operation.state), ("approved", "completed", "committed"))
            self.assertEqual(len(list(db.scalars(select(ApprovalDecision).where(ApprovalDecision.approval_id == self.approval_id)))), 1)
            self.assertEqual(len(list(db.scalars(select(CodeVersion).where(CodeVersion.approval_id == self.approval_id)))), 1)
        self.assertEqual(operations.recover_pending_approval_operations(), 0)

    def test_filesystem_applied_before_database_update_is_completed_idempotently(self):
        with self.sessions() as db:
            approval = db.get(ApprovalRequest, self.approval_id)
            task = db.get(Task, self.task_id)
            apply_approved_files(self.project_root, approval.details["files"],
                self.root / "storage" / "versions" / self.project.id, task.id,
                snapshot_name=f"approval-{approval.id}")
        # Simulate process exit after file changes and journal are durable, before DB state update.
        self.assertEqual(operations.recover_pending_approval_operations(), 1)
        with self.sessions() as db:
            self.assertEqual(db.get(ApprovalRequest, self.approval_id).decision, "approved")
            self.assertEqual(len(list(db.scalars(select(ApprovalDecision).where(ApprovalDecision.approval_id == self.approval_id)))), 1)
            self.assertEqual(len(list(db.scalars(select(CodeVersion).where(CodeVersion.approval_id == self.approval_id)))), 1)


if __name__ == "__main__":
    unittest.main()
