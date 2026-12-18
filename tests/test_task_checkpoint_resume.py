from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


NEEDED = ("sqlalchemy", "langgraph")


class TaskCheckpointResumeTests(unittest.TestCase):
    @unittest.skipUnless(all(importlib.util.find_spec(name) for name in NEEDED),
                         "SQLAlchemy/LangGraph are not installed")
    def test_persisted_graph_state_resumes_after_worker_restart(self):
        with tempfile.TemporaryDirectory(prefix="task-checkpoint-") as temporary:
            root = Path(temporary) / "project"
            root.mkdir()
            (root / "README.md").write_text("checkpoint test project", encoding="utf-8")
            db_path = (Path(temporary) / "agent.db").as_posix()
            env = os.environ.copy()
            env.update({
                "APP_ENV": "test",
                "DATABASE_URL": f"sqlite:///{db_path}",
                "APP_DATABASE_HOST": "",
                "REDIS_URL": "redis://127.0.0.1:6379/0",
                "APP_REDIS_URL": "",
                "APP_REDIS_HOST": "",
                "JWT_SECRET_KEY": "checkpoint-test-signing-key-long-enough-123456",
                "APP_SECRET_KEY": "",
                "MEMORY_ENABLED": "false",
                "LLM_PROVIDER": "local",
                "STORAGE_ROOT": str(Path(temporary) / "storage"),
                "PROJECTS_DIR": str(Path(temporary) / "projects"),
                "LOGS_DIR": str(Path(temporary) / "logs"),
                "PROJECT_ROOT_FOR_TEST": str(root),
            })
            first_process = r'''
import os
from datetime import datetime, timedelta, timezone
from app.db import Base, SessionLocal, engine
from app.models import Project, Role, Task, User
import app.agent.runtime as runtime

Base.metadata.create_all(engine)
with SessionLocal() as db:
    db.add_all([Role(name='engineer', description='test'), Role(name='admin', description='test'),
                Role(name='reviewer', description='test')])
    db.flush()
    user = User(email='checkpoint@example.invalid', full_name='Checkpoint', password_hash='unused', role='engineer')
    db.add(user)
    db.flush()
    project = Project(owner_id=user.id, name='Checkpoint project', description='', root_path=os.environ['PROJECT_ROOT_FOR_TEST'])
    db.add(project)
    db.flush()
    task = Task(project_id=project.id, created_by=user.id, title='Resume this task', description='Inspect files', status='queued')
    db.add(task)
    db.commit()
    task_id = task.id

real_build_graph = runtime.build_graph
class SimulatedWorkerCrash(BaseException): pass
def build_until_checkpoint(provider, sandbox, emit, **kwargs):
    persist = kwargs['checkpoint']
    def persist_then_crash(state):
        persist(state)
        if state['_resume_at'] == 'plan':
            raise SimulatedWorkerCrash()
    kwargs['checkpoint'] = persist_then_crash
    return real_build_graph(provider, sandbox, emit, **kwargs)
runtime.build_graph = build_until_checkpoint
try:
    runtime.run_task(task_id)
except SimulatedWorkerCrash:
    pass
else:
    raise AssertionError('Expected simulated process interruption')
with SessionLocal() as db:
    task = db.get(Task, task_id)
    assert task.status == 'running'
    assert task.checkpoint_node == 'plan'
    assert task.checkpoint['_resume_at'] == 'plan'
    task.updated_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db.commit()
'''
            result = subprocess.run([sys.executable, "-c", first_process], cwd=Path(__file__).resolve().parents[1],
                                    env=env, capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, "Checkpoint crash phase failed: " + result.stderr[-2000:])

            resume_process = r'''
from sqlalchemy import select
from app.db import SessionLocal, engine
from app.models import AgentEvent, AgentSession, Task, TaskStep
from app.worker import _recover_stale_tasks
from app.agent.runtime import run_task

assert _recover_stale_tasks() == 1
with SessionLocal() as db:
    task_id = db.scalar(select(Task.id))
run_task(task_id, None)
with SessionLocal() as db:
    task = db.get(Task, task_id)
    assert task.status == 'completed', task.status
    assert task.checkpoint == {}
    assert task.checkpoint_node is None
    assert len(list(db.scalars(select(AgentSession).where(AgentSession.task_id == task_id)))) == 1
    analysis_events = list(db.scalars(select(AgentEvent).where(AgentEvent.task_id == task_id,
        AgentEvent.kind == 'requirement_analysis_started')))
    assert len(analysis_events) == 1
    assert len(list(db.scalars(select(TaskStep).where(TaskStep.task_id == task_id)))) > 2
engine.dispose()
'''
            result = subprocess.run([sys.executable, "-c", resume_process], cwd=Path(__file__).resolve().parents[1],
                                    env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, "Checkpoint resume phase failed: " + result.stderr[-3000:])


if __name__ == "__main__":
    unittest.main()
