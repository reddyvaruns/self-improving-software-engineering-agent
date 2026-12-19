from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base
from app.models import AgentEvent, AgentIncident, Project, Role, Task, User, WorkflowObserverCursor
from app.self_improvement.evidence import recurring_patterns
from app.workflow_observer.observer import observe_failure
from app.workflow_observer.worker import process_pending_events


class WorkflowObserverTests(unittest.TestCase):
    def test_failure_observation_is_redacted_scoped_and_idempotent(self):
        with tempfile.TemporaryDirectory() as temporary:
            engine = create_engine(f"sqlite:///{(Path(temporary) / 'observer.db').as_posix()}")
            Base.metadata.create_all(engine)
            with Session(engine) as db:
                db.add(Role(name="engineer", description="Standard user")); db.flush()
                user = User(email="owner@example.invalid", full_name="Owner", password_hash="unused", role="engineer")
                db.add(user); db.flush()
                project = Project(owner_id=user.id, name="Project", description="", root_path=str(Path(temporary) / "project"))
                db.add(project); db.flush()
                task = Task(project_id=project.id, created_by=user.id, title="Task", description="safe", status="failed")
                db.add(task); db.flush()
                first = observe_failure(db, user_id=user.id, project_id=project.id, task_id=task.id,
                                        stage="analyze", status="blocked", error_type="ProviderUnavailable")
                duplicate = observe_failure(db, user_id=user.id, project_id=project.id, task_id=task.id,
                                            stage="analyze", status="blocked", error_type="ProviderUnavailable")
                db.commit()
                self.assertEqual(first.id, duplicate.id)
                self.assertEqual(first.category, "provider_failure")
                self.assertNotIn("prompt", str(first.evidence).lower())
                self.assertEqual(len(list(db.scalars(select(AgentIncident)))), 1)
            engine.dispose()

    def test_pattern_evidence_counts_independent_tasks_not_retries(self):
        incidents = [
            {"user_id": "u1", "task_id": "same", "category": "provider_failure"},
            {"user_id": "u1", "task_id": "same", "category": "provider_failure"},
            {"user_id": "u1", "task_id": "other", "category": "provider_failure"},
            {"user_id": "u2", "task_id": "third", "category": "provider_failure"},
        ]
        patterns = recurring_patterns(incidents)
        self.assertEqual(patterns[0]["independent_task_count"], 2)
        self.assertTrue(patterns[0]["eligible_for_review"])
        self.assertFalse(patterns[1]["eligible_for_review"])

    def test_independent_observer_consumes_durable_events_with_restart_safe_cursor(self):
        with tempfile.TemporaryDirectory() as temporary:
            engine = create_engine(f"sqlite:///{(Path(temporary) / 'observer-worker.db').as_posix()}")
            Base.metadata.create_all(engine)
            factory = sessionmaker(bind=engine, expire_on_commit=False)
            with factory() as db:
                db.add(Role(name="engineer", description="Standard user")); db.flush()
                user = User(email="worker-owner@example.invalid", full_name="Owner", password_hash="unused", role="engineer")
                db.add(user); db.flush()
                project = Project(owner_id=user.id, name="Project", description="", root_path=str(Path(temporary) / "project"))
                db.add(project); db.flush()
                task = Task(project_id=project.id, created_by=user.id, title="Task", description="safe", status="blocked")
                db.add(task); db.flush()
                db.add(AgentEvent(task_id=task.id, kind="requirement_analysis_failed", message="Provider unavailable",
                                  payload={"stage": "analyze", "status": "blocked", "error_type": "ProviderUnavailable"}))
                db.commit()
                first_event_id = db.scalar(select(AgentEvent.id).order_by(AgentEvent.id))
            self.assertEqual(process_pending_events(factory, batch_size=1), 1)
            with factory() as db:
                task = db.scalar(select(Task))
                db.add(AgentEvent(task_id=task.id, kind="error", message="Provider unavailable",
                                  payload={"stage": "analyze", "status": "blocked", "error_type": "ProviderUnavailable"}))
                db.commit()
            self.assertEqual(process_pending_events(factory, batch_size=1), 1)
            with factory() as db:
                self.assertEqual(len(list(db.scalars(select(AgentIncident)))), 1)
                cursor = db.get(WorkflowObserverCursor, "workflow-observer")
                self.assertGreater(cursor.last_event_id, first_event_id)
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
