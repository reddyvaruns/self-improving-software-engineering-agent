"""HTTP integration coverage for secure project deletion."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

NEEDED = ("fastapi", "sqlalchemy", "httpx", "pydantic")


class ProjectDeletionTests(unittest.TestCase):
    @unittest.skipUnless(all(importlib.util.find_spec(name) for name in NEEDED), "API dependencies unavailable")
    def test_delete_authorization_guards_and_storage_cleanup(self):
        with tempfile.TemporaryDirectory(prefix="forge-delete-test-") as temporary:
            env = os.environ.copy()
            env.update({"APP_ENV": "test", "DATABASE_URL": f"sqlite:///{(Path(temporary) / 'db.sqlite').as_posix()}",
                "APP_DATABASE_HOST": "", "REDIS_URL": "redis://127.0.0.1:6379/0", "APP_REDIS_URL": "", "APP_REDIS_HOST": "",
                "JWT_SECRET_KEY": "test-signing-key-that-is-long-enough-1234567890", "APP_SECRET_KEY": "",
                "LLM_PROVIDER": "local", "LLM_API_KEY": "", "LLM_MODEL": "local-planner", "APP_HOST": "127.0.0.1",
                "APP_PORT": "18001", "FRONTEND_PORT": "15174", "STORAGE_ROOT": str(Path(temporary) / "storage"),
                "PROJECTS_DIR": str(Path(temporary) / "projects"), "LOGS_DIR": str(Path(temporary) / "logs"), "MEMORY_ENABLED": "false"})
            script = r'''
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app
from app.db import Base, SessionLocal, engine
from app.models import Project, Task, ApprovalRequest, AgentIncident, ProjectFileMetadata, User
Base.metadata.create_all(engine)
with TestClient(app) as c:
    def register(email):
        r=c.post('/api/v1/auth/register', json={'email':email,'full_name':'Test','password':'long-test-password-12345'}); assert r.status_code==201,r.text
        t=c.post('/api/v1/auth/login', json={'email':email,'password':'long-test-password-12345'}).json()['access_token']; return {'Authorization':'Bearer '+t}
    owner=register('owner@example.invalid'); other=register('other@example.invalid')
    assert c.delete('/api/v1/projects/missing').status_code==401
    def create(name, headers=owner):
        r=c.post('/api/v1/projects',headers=headers,json={'name':name,'description':''}); assert r.status_code==201,r.text; return r.json()
    blocked=create('Running')
    with SessionLocal() as db:
        task=Task(project_id=blocked['id'],created_by=db.query(__import__('app.models',fromlist=['User']).User).filter_by(email='owner@example.invalid').first().id,title='running',description='',status='running'); db.add(task); db.commit()
    assert c.delete('/api/v1/projects/'+blocked['id'],headers=owner).status_code==409
    pending=create('Pending')
    with SessionLocal() as db:
        task=Task(project_id=pending['id'],created_by=db.query(__import__('app.models',fromlist=['User']).User).filter_by(email='owner@example.invalid').first().id,title='done',description='',status='completed'); db.add(task); db.flush(); db.add(ApprovalRequest(task_id=task.id,requested_by=task.created_by,action='apply_code_changes',details={},decision='pending')); db.commit()
    assert c.delete('/api/v1/projects/'+pending['id'],headers=owner).status_code==409
    protected=create('Owned by someone else',other)
    assert c.delete('/api/v1/projects/'+protected['id'],headers=owner).status_code==403
    assert Path(protected['root_path']).is_dir()
    target=create('Delete me'); root=Path(target['root_path']); (root/'sample.txt').write_text('safe')
    with SessionLocal() as db:
        owner_id=db.query(User).filter_by(email='owner@example.invalid').first().id
        task=Task(project_id=target['id'],created_by=owner_id,title='done',description='',status='completed'); db.add(task); db.flush()
        task_id=task.id
        metadata=ProjectFileMetadata(project_id=target['id'],path='sample.txt',size_bytes=4,sha256='0'*64); db.add(metadata)
        db.add(AgentIncident(user_id=owner_id,project_id=target['id'],task_id=task.id,category='provider_failure',severity='medium',stage='analyze',summary='safe summary',evidence={'status':'failed'})); db.commit()
    assert len(c.get('/api/v1/observations',headers=owner).json()) == 1
    assert c.get('/api/v1/observations',headers=other).json() == []
    outside=Path(__import__('os').environ['STORAGE_ROOT'])/'keep.txt'; outside.parent.mkdir(parents=True,exist_ok=True); outside.write_text('keep')
    versions=outside.parent/'versions'/target['id']; versions.mkdir(parents=True); (versions/'snapshot.txt').write_text('snapshot')
    assert c.delete('/api/v1/projects/'+target['id'],headers=owner).status_code==204
    assert not root.exists() and not versions.exists() and outside.read_text()=='keep'
    with SessionLocal() as db:
        assert db.get(Task,task_id) is None
        assert db.query(AgentIncident).filter_by(project_id=target['id']).count() == 0
        assert db.query(ProjectFileMetadata).filter_by(project_id=target['id']).count() == 0
    assert c.get('/api/v1/projects/'+target['id'],headers=owner).status_code==404
    assert c.delete('/api/v1/projects/'+target['id'],headers=owner).status_code==404
'''
            result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1], env=env,
                                    capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
