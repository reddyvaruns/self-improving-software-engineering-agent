"""Opt-in end-to-end acceptance using temporary SQLite state and the local Docker Engine."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class LiveDockerWorkflowTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("FORGE_RUN_LIVE_DOCKER_E2E") == "1",
                         "set FORGE_RUN_LIVE_DOCKER_E2E=1 to run the isolated live Docker acceptance")
    def test_owner_task_sandbox_approval_and_rollback(self):
        with tempfile.TemporaryDirectory(prefix="forge-live-workflow-") as temporary:
            project_root = Path(temporary) / "projects"
            env = os.environ.copy()
            env.update({
                "APP_ENV": "test",
                "DATABASE_URL": f"sqlite:///{(Path(temporary) / 'workflow.db').as_posix()}",
                "APP_DATABASE_HOST": "",
                "APP_REDIS_URL": "",
                "APP_REDIS_HOST": "",
                "REDIS_URL": "redis://127.0.0.1:6379/0",
                "JWT_SECRET_KEY": "live-workflow-test-signing-key-long-enough-123456",
                "APP_SECRET_KEY": "",
                "MEMORY_ENABLED": "false",
                "LLM_PROVIDER": "local",
                "STORAGE_ROOT": str(Path(temporary) / "storage"),
                "PROJECTS_DIR": str(project_root),
                "LOGS_DIR": str(Path(temporary) / "logs"),
                "SANDBOX_IMAGE": "engineering-agent-sandbox-python:0.1.0",
                "SANDBOX_NETWORK_ENABLED": "false",
            })
            script = r'''
import json
from fastapi.testclient import TestClient
from app.main import app
from app.db import Base, SessionLocal, engine
from app.models import TestRun
from app.agent import runtime
import app.worker as worker

class Provider:
    name = "acceptance-provider"
    def complete(self, system, prompt):
        if system.startswith("Analyze"):
            return "Acceptance: add() sums two integers and has a regression test."
        if system.startswith("Return a JSON array"):
            return '[{"step":"Implement add and test its behavior"}]'
        if system.startswith("You are a careful software engineer"):
            return json.dumps({"files": {
                "calculator.py": "def add(left, right):\n    return left + right\n",
                "tests/test_calculator.py": "from calculator import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
            }})
        if system.startswith("You are the independent code review specialist"):
            return '{"findings":[]}'
        raise AssertionError("Unexpected provider call: " + system)

runtime.configured_provider = lambda: Provider()
Base.metadata.create_all(engine)
with TestClient(app) as client:
    registration = client.post("/api/v1/auth/register", json={
        "email":"owner@example.invalid", "full_name":"Workflow Owner",
        "password":"a-long-live-workflow-password-123"})
    assert registration.status_code == 201, registration.text
    token = client.post("/api/v1/auth/login", json={
        "email":"owner@example.invalid", "password":"a-long-live-workflow-password-123"}).json()["access_token"]
    headers = {"Authorization":"Bearer " + token}
    project = client.post("/api/v1/projects", headers=headers,
        json={"name":"Synthetic calculator", "description":"temporary acceptance fixture"})
    assert project.status_code == 201, project.text
    root = __import__("pathlib").Path(project.json()["root_path"])
    task_response = client.post("/api/v1/projects/" + project.json()["id"] + "/tasks", headers=headers,
        json={"title":"Implement addition", "description":"Add an integer add function with regression coverage."})
    assert task_response.status_code == 202, task_response.text
    task_id = task_response.json()["id"]
    claimed = worker._claim_next()
    assert claimed == task_id, claimed
    runtime.run_task(claimed)
    detail = client.get("/api/v1/tasks/" + task_id, headers=headers).json()
    with SessionLocal() as db:
        test_runs = [(item.status, item.output[-2000:]) for item in db.query(TestRun).filter_by(task_id=task_id).all()]
    assert detail["status"] == "awaiting_approval", {"task": detail, "test_runs": test_runs}
    approvals = client.get("/api/v1/approvals", headers=headers).json()
    assert len(approvals) == 1, approvals
    approval_id = approvals[0]["id"]
    decision = client.post("/api/v1/approvals/" + approval_id + "/decision", headers=headers,
        json={"decision":"approved", "note":"live Docker acceptance"})
    assert decision.status_code == 200, decision.text
    assert (root / "calculator.py").read_text(encoding="utf-8").startswith("def add")
    versions = client.get("/api/v1/projects/" + project.json()["id"] + "/versions", headers=headers).json()["versions"]
    assert versions, versions
    rollback = client.post("/api/v1/projects/" + project.json()["id"] + "/versions/" + versions[0]["id"] + "/rollback", headers=headers)
    assert rollback.status_code == 200, rollback.text
    assert not (root / "calculator.py").exists()
engine.dispose()
'''
            result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
                                    env=env, capture_output=True, text=True, timeout=180)
            self.assertEqual(result.returncode, 0,
                             "Live Docker workflow acceptance failed:\n" + result.stderr[-6000:] + result.stdout[-2000:])


if __name__ == "__main__":
    unittest.main()
