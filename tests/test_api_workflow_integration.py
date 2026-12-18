"""Subprocess integration test for auth → project → LangGraph task → approval → rollback.

Uses a temporary SQLite database only when the runtime dependencies are available;
production/application persistence remains PostgreSQL-only.
"""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


NEEDED = ("fastapi", "sqlalchemy", "langgraph", "httpx", "pydantic")


class APIWorkflowIntegrationTests(unittest.TestCase):
    @unittest.skipUnless(all(importlib.util.find_spec(name) for name in NEEDED),
                         "FastAPI/SQLAlchemy/LangGraph dependencies are not installed")
    def test_auth_task_approval_apply_and_rollback(self):
        with tempfile.TemporaryDirectory(prefix="forge-api-test-") as temporary:
            db_path = (Path(temporary) / "integration.db").as_posix()
            env = os.environ.copy()
            env.update({
                "APP_ENV": "test",
                "DATABASE_URL": f"sqlite:///{db_path}",
                "APP_DATABASE_HOST": "",
                "REDIS_URL": "redis://127.0.0.1:6379/0",
                "APP_REDIS_URL": "",
                "APP_REDIS_HOST": "",
                "JWT_SECRET_KEY": "test-signing-key-that-is-long-enough-1234567890",
                "APP_SECRET_KEY": "",
                "LLM_PROVIDER": "local",
                "LLM_API_KEY": "",
                "LLM_MODEL": "local-planner",
                "APP_HOST": "127.0.0.1",
                "APP_PORT": "18000",
                "FRONTEND_PORT": "15173",
                "STORAGE_ROOT": str(Path(temporary) / "storage"),
                "PROJECTS_DIR": str(Path(temporary) / "projects"),
                "LOGS_DIR": str(Path(temporary) / "logs"),
                "SANDBOX_NETWORK_ENABLED": "false",
            })
            script = r'''
from fastapi.testclient import TestClient
from app.main import app
from app.db import SessionLocal
from app.models import ApprovalRequest, Task
from app.agent.runtime import run_task
with TestClient(app) as client:
    created = client.post('/api/v1/auth/register', json={
        'email':'owner@example.invalid','full_name':'Workspace Owner',
        'password':'a-long-test-password-123'})
    assert created.status_code == 201, created.text
    token = client.post('/api/v1/auth/login', json={
        'email':'owner@example.invalid','password':'a-long-test-password-123'}).json()['access_token']
    headers = {'Authorization': 'Bearer ' + token}
    project = client.post('/api/v1/projects', headers=headers,
        json={'name':'Demo project','description':'temporary integration test'})
    assert project.status_code == 201, project.text
    project_id = project.json()['id']
    root = __import__('pathlib').Path(project.json()['root_path'])
    (root / 'example.py').write_text('old content\n', encoding='utf-8')
    response = client.post(f'/api/v1/projects/{project_id}/tasks', headers=headers,
        json={'title':'Inspect project','description':'Analyze current repository and report test status'})
    assert response.status_code == 202, response.text
    task = response.json()
    run_task(task['id'])
    detail = client.get(f"/api/v1/tasks/{task['id']}", headers=headers).json()
    assert detail['status'] == 'completed', detail
    assert client.get('/api/v1/dashboard', headers=headers).json()['task_count'] == 1
    reviewer = client.post('/api/v1/auth/register', json={
        'email':'reviewer@example.invalid','full_name':'Change Reviewer',
        'password':'a-long-reviewer-password-123'}).json()
    assert client.patch(f"/api/v1/users/{reviewer['id']}/role?role=reviewer", headers=headers).status_code == 200
    reviewer_token = client.post('/api/v1/auth/login', json={
        'email':'reviewer@example.invalid','password':'a-long-reviewer-password-123'}).json()['access_token']
    reviewer_headers = {'Authorization': 'Bearer ' + reviewer_token}
    with SessionLocal() as db:
        db.get(Task, task['id']).status = 'awaiting_approval'
        approval = ApprovalRequest(task_id=task['id'], requested_by=created.json()['id'],
            action='apply_code_changes', details={'files':{'example.py':'new content\n'},
            'diff':'-old content\n+new content\n','tests':{'available':False}})
        db.add(approval)
        db.commit()
        approval_id = approval.id
    decision = client.post(f'/api/v1/approvals/{approval_id}/decision', headers=reviewer_headers,
        json={'decision':'approved','note':'integration approval'})
    assert decision.status_code == 200, decision.text
    assert client.post(f'/api/v1/approvals/{approval_id}/decision', headers=reviewer_headers,
        json={'decision':'rejected','note':'duplicate decision'}).status_code == 409
    assert (root / 'example.py').read_text(encoding='utf-8') == 'new content\n'
    versions = client.get(f'/api/v1/projects/{project_id}/versions', headers=headers).json()['versions']
    assert versions
    rollback = client.post(f"/api/v1/projects/{project_id}/versions/{versions[0]['id']}/rollback", headers=reviewer_headers)
    assert rollback.status_code == 200, rollback.text
    assert (root / 'example.py').read_text(encoding='utf-8') == 'old content\n'
    with SessionLocal() as db:
        db.get(Task, task['id']).status = 'awaiting_approval'
        rejected = ApprovalRequest(task_id=task['id'], requested_by=created.json()['id'],
            action='apply_code_changes', details={'files':{'example.py':'must not be written\n'}})
        db.add(rejected)
        db.commit()
        rejected_id = rejected.id
    rejection = client.post(f'/api/v1/approvals/{rejected_id}/decision', headers=reviewer_headers,
        json={'decision':'rejected','note':'regression rejection'})
    assert rejection.status_code == 200, rejection.text
    assert (root / 'example.py').read_text(encoding='utf-8') == 'old content\n'
    queued_tests = client.post(f"/api/v1/tasks/{task['id']}/tests", headers=headers)
    assert queued_tests.status_code == 202, queued_tests.text
    assert queued_tests.json()['status'] == 'queued'
    assert client.get(f"/api/v1/tasks/{task['id']}/events", headers=headers).json()
'''
            result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
                                    env=env, capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0,
                             "API integration subprocess failed:\n" + result.stderr[-5000:])


if __name__ == "__main__":
    unittest.main()
