from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


NEEDED = ("sqlalchemy", "langgraph")


class WorkerTestQueueTests(unittest.TestCase):
    @unittest.skipUnless(all(importlib.util.find_spec(name) for name in NEEDED),
                         "SQLAlchemy/LangGraph are not installed")
    def test_manual_test_run_is_claimed_and_persisted_by_worker(self):
        with tempfile.TemporaryDirectory(prefix="worker-test-queue-") as temporary:
            project_root = Path(temporary) / "project"
            project_root.mkdir()
            (project_root / "test_demo.py").write_text("def test_example(): pass\n", encoding="utf-8")
            env = os.environ.copy()
            env.update({
                "APP_ENV": "test",
                "DATABASE_URL": f"sqlite:///{(Path(temporary) / 'worker.db').as_posix()}",
                "APP_DATABASE_HOST": "",
                "REDIS_URL": "redis://127.0.0.1:6379/0",
                "APP_REDIS_URL": "",
                "APP_REDIS_HOST": "",
                "JWT_SECRET_KEY": "worker-test-signing-key-long-enough-123456789",
                "APP_SECRET_KEY": "",
                "MEMORY_ENABLED": "false",
                "LLM_PROVIDER": "local",
                "STORAGE_ROOT": str(Path(temporary) / "storage"),
                "PROJECTS_DIR": str(Path(temporary) / "projects"),
                "LOGS_DIR": str(Path(temporary) / "logs"),
            })
            script = r'''
from pathlib import Path
from app.db import Base, SessionLocal, engine
from app.models import AgentEvent, Project, Role, Task, TestRun, User
import app.worker as worker
from app.sandbox import SandboxResult

Base.metadata.create_all(engine)
with SessionLocal() as db:
    db.add_all([Role(name='engineer', description='test'), Role(name='admin', description='test'),
                Role(name='reviewer', description='test')])
    db.flush()
    user = User(email='worker@example.invalid', full_name='Worker', password_hash='unused', role='engineer')
    db.add(user)
    db.flush()
    project = Project(owner_id=user.id, name='Worker test', description='', root_path=__PROJECT_ROOT__)
    db.add(project)
    db.flush()
    task = Task(project_id=project.id, created_by=user.id, title='Run tests', description='test', status='queued')
    db.add(task)
    db.flush()
    run = TestRun(task_id=task.id, status='queued', output='queued')
    db.add(run)
    db.commit()
    run_id, task_id = run.id, task.id

class FakeSandbox:
    def run(self, source: Path, command: str, *, image: str):
        assert source == Path(__PROJECT_ROOT__)
        assert command == 'python -m pytest -p no:cacheprovider -q'
        assert image == worker.settings.sandbox_image
        return SandboxResult(True, True, 0, 'all tests passed', 0.2)

worker.DockerSandbox = FakeSandbox
claimed = worker._claim_next_test()
assert claimed == run_id, claimed
worker._run_test_run(claimed)
with SessionLocal() as db:
    saved = db.get(TestRun, run_id)
    assert saved.status == 'passed', saved.status
    assert saved.exit_code == 0
    assert db.query(AgentEvent).filter_by(task_id=task_id, kind='manual_test_finished').count() == 1
engine.dispose()
'''.replace("__PROJECT_ROOT__", repr(str(project_root)))
            result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
                                    env=env, capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, "Worker test queue integration failed: " + result.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
