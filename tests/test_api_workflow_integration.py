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
                "MEMORY_ENABLED": "false",
            })
            script = r'''
from fastapi.testclient import TestClient
from app.main import app
from app.db import Base, SessionLocal, engine
from app.models import ApprovalRequest, Task
from app.agent.runtime import run_task
Base.metadata.create_all(engine)
with TestClient(app) as client:
    assert app.state.memory is None, 'disabled memory should not initialize an embedded Chroma store'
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
    assert detail['status'] == 'blocked', detail
    assert client.get('/api/v1/dashboard', headers=headers).json()['task_count'] == 1
    reviewer = client.post('/api/v1/auth/register', json={
        'email':'reviewer@example.invalid','full_name':'Change Reviewer',
        'password':'a-long-reviewer-password-123'}).json()
    assert reviewer['role'] == 'engineer'
    reviewer_token = client.post('/api/v1/auth/login', json={
        'email':'reviewer@example.invalid','password':'a-long-reviewer-password-123'}).json()['access_token']
    reviewer_headers = {'Authorization': 'Bearer ' + reviewer_token}
    assert client.get(f'/api/v1/projects/{project_id}', headers=reviewer_headers).status_code == 403
    assert client.get(f"/api/v1/tasks/{task['id']}", headers=reviewer_headers).status_code == 403
    assert client.get(f'/api/v1/projects/{project_id}/repository/files', headers=reviewer_headers).status_code == 403
    assert client.get('/api/v1/projects', headers=reviewer_headers).json() == []
    assert client.get('/api/v1/dashboard', headers=reviewer_headers).json()['project_count'] == 0
    with SessionLocal() as db:
        db.get(Task, task['id']).status = 'awaiting_approval'
        approval = ApprovalRequest(task_id=task['id'], requested_by=created.json()['id'],
            action='apply_code_changes', details={'files':{'example.py':'new content\n'},
            'diff':'-old content\n+new content\n','tests':{'available':True,'passed':True,'status':'passed'}})
        db.add(approval)
        db.commit()
        approval_id = approval.id
        approval.details = {**approval.details, 'tests':{'available':False,'passed':False,'status':'blocked'}}
        db.commit()
    assert client.get('/api/v1/approvals', headers=reviewer_headers).json() == []
    assert client.post(f'/api/v1/approvals/{approval_id}/decision', headers=reviewer_headers,
        json={'decision':'rejected','note':'cross-user attempt'}).status_code == 403
    untested = client.post(f'/api/v1/approvals/{approval_id}/decision', headers=headers,
        json={'decision':'approved','note':'must be rejected until tests pass'})
    assert untested.status_code == 409, untested.text
    assert (root / 'example.py').read_text(encoding='utf-8') == 'old content\n'
    with SessionLocal() as db:
        approval = db.get(ApprovalRequest, approval_id)
        approval.details = {**approval.details, 'tests':{'available':True,'passed':True,'status':'passed'}}
        db.commit()
    decision = client.post(f'/api/v1/approvals/{approval_id}/decision', headers=headers,
        json={'decision':'approved','note':'integration approval'})
    assert decision.status_code == 200, decision.text
    assert client.post(f'/api/v1/approvals/{approval_id}/decision', headers=headers,
        json={'decision':'rejected','note':'duplicate decision'}).status_code == 409
    assert (root / 'example.py').read_text(encoding='utf-8') == 'new content\n'
    versions = client.get(f'/api/v1/projects/{project_id}/versions', headers=headers).json()['versions']
    assert versions
    rollback = client.post(f"/api/v1/projects/{project_id}/versions/{versions[0]['id']}/rollback", headers=headers)
    assert rollback.status_code == 200, rollback.text
    assert (root / 'example.py').read_text(encoding='utf-8') == 'old content\n'
    with SessionLocal() as db:
        db.get(Task, task['id']).status = 'awaiting_approval'
        rejected = ApprovalRequest(task_id=task['id'], requested_by=created.json()['id'],
            action='apply_code_changes', details={'files':{'example.py':'must not be written\n'},
            'tests':{'available':True,'passed':True,'status':'passed'}})
        db.add(rejected)
        db.commit()
        rejected_id = rejected.id
    rejection = client.post(f'/api/v1/approvals/{rejected_id}/decision', headers=headers,
        json={'decision':'rejected','note':'regression rejection'})
    assert rejection.status_code == 200, rejection.text
    assert (root / 'example.py').read_text(encoding='utf-8') == 'old content\n'
    queued_tests = client.post(f"/api/v1/tasks/{task['id']}/tests", headers=headers)
    assert queued_tests.status_code == 202, queued_tests.text
    assert queued_tests.json()['status'] == 'queued'
    assert client.get(f"/api/v1/tasks/{task['id']}/events", headers=headers).json()
    assert client.post('/api/v1/auth/logout', headers=headers).status_code == 200
    assert client.get('/api/v1/auth/me', headers=headers).status_code == 401
'''
            result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
                                    env=env, capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0,
                             "API integration subprocess failed:\n" + result.stderr[-5000:])


if __name__ == "__main__":
    unittest.main()
