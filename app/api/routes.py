from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..cache import allow_login, clear_login_limit
from ..config import settings
from ..db import SessionLocal, get_db
from ..models import (AgentEvent, AgentIncident, AgentSession, ApprovalDecision as ApprovalDecisionRecord, ApprovalOperation, ApprovalRequest,
                      AuditLog, CodeVersion, EngineeringReport, HealthcareAppointment,
                      HealthcareDoctor, HealthcarePatient, ModelCall, PerformanceEvaluation,
                      Project, ProjectFileMetadata, RevokedToken, Task, TestRun, User)
from ..repository import (
    MAX_ZIP_UPLOAD_BYTES,
    apply_approved_files,
    extract_repository_zip,
    list_files,
    project_file,
    read_file,
    restore_snapshot,
)
from ..redaction import contains_sensitive_value, redact_sensitive
from ..schemas import (ApprovalDecision, AppointmentCreate, DoctorCreate, Login,
                       PatientCreate, ProjectCreate, ProjectResponse, Registration,
                       ProjectUpdate, TaskCreate, TaskResponse, TokenResponse, UserResponse)
from ..security import hash_password, issue_token, verify_password, decode_token, token_identifier
from .deps import current_user
from ..self_improvement.evidence import recurring_patterns

log = logging.getLogger(__name__)
router = APIRouter()


def _audit(db: Session, actor: User | None, action: str, kind: str, entity_id: str, details: dict | None = None) -> None:
    details = details or {}
    project_id = entity_id if kind == "project" else details.get("project_id")
    task_id = entity_id if kind == "task" else details.get("task_id")
    if kind == "approval":
        approval = db.get(ApprovalRequest, entity_id)
        task = db.get(Task, approval.task_id) if approval else None
        task_id = task.id if task else task_id
        project_id = task.project_id if task else project_id
    # Ensure newly-created project/task rows exist before their audit FK is written.
    db.flush()
    db.add(AuditLog(actor_id=actor.id if actor else None, action=action, entity_type=kind,
                    entity_id=entity_id, project_id=project_id, task_id=task_id, details=details))


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _project(db: Session, project_id: str, user: User) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "Project not found")
    if project.owner_id != user.id:
        raise HTTPException(403, "Project access denied")
    return project


def _task(db: Session, task_id: str, user: User) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(404, "Task not found")
    _project(db, task.project_id, user)
    return task


@router.post("/auth/register", response_model=UserResponse, status_code=201)
def register(body: Registration, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(422, "A valid email address is required")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists")
    try:
        user = User(email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.password), role="engineer")
        db.add(user)
        db.flush()
        _audit(db, user, "user_registered", "user", user.id)
        db.commit()
        db.refresh(user)
        return user
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from None
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists") from None


@router.post("/auth/login", response_model=TokenResponse)
def login(body: Login, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if not allow_login(email):
        raise HTTPException(429, "Too many sign-in attempts; wait a few minutes and try again")
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not user.active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Email or password is incorrect")
    clear_login_limit(email)
    seconds = settings.access_token_minutes * 60
    return TokenResponse(access_token=issue_token(user.id, user.role, settings.jwt_secret, seconds), expires_in=seconds)


@router.get("/auth/me", response_model=UserResponse)
def me(user: User = Depends(current_user)):
    return user


@router.post("/auth/logout")
def logout(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    authorization = request.headers.get("Authorization", "")
    token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    claims = decode_token(token, settings.jwt_secret)
    token_id = token_identifier(token, claims)
    expires_at = datetime.fromtimestamp(int(claims["exp"]), timezone.utc)
    if db.get(RevokedToken, token_id) is None:
        db.add(RevokedToken(jti=token_id, expires_at=expires_at))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # Concurrent logout of the same token is idempotent.
            if db.get(RevokedToken, token_id) is None:
                raise
    _audit(db, user, "user_logged_out", "session", token_id)
    db.commit()
    return {"revoked": True}


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), user: User = Depends(current_user)):
    owned_projects = select(Project.id).where(Project.owner_id == user.id)
    project_filter = Task.project_id.in_(owned_projects)
    project_stmt = select(func.count()).select_from(Project)
    project_stmt = project_stmt.where(Project.owner_id == user.id)
    project_count = db.scalar(project_stmt) or 0
    task_count = db.scalar(select(func.count()).select_from(Task).where(project_filter)) or 0
    status_rows = db.execute(select(Task.status, func.count()).where(project_filter).group_by(Task.status)).all()
    recent = list(db.scalars(select(Task).where(project_filter).order_by(Task.created_at.desc()).limit(10)))
    return {"project_count": project_count, "task_count": task_count,
            "tasks_by_status": {status: count for status, count in status_rows},
            "recent_tasks": [TaskResponse.model_validate(task).model_dump(mode="json") for task in recent]}


@router.post("/projects", response_model=ProjectResponse, status_code=201)
def create_project(body: ProjectCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project_id = str(uuid.uuid4())
    root = settings.projects_dir / project_id
    root.mkdir(parents=True, exist_ok=False)
    project = Project(id=project_id, owner_id=user.id, name=body.name.strip(), description=body.description, root_path=str(root))
    db.add(project)
    _audit(db, user, "project_created", "project", project_id)
    try:
        db.commit()
        db.refresh(project)
    except Exception:
        db.rollback()
        # An empty directory has no project state and can be safely removed on failed insert.
        root.rmdir()
        raise
    return project


@router.get("/projects", response_model=list[ProjectResponse])
def projects(db: Session = Depends(get_db), user: User = Depends(current_user), limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    stmt = select(Project).order_by(Project.created_at.desc()).offset(offset).limit(limit)
    stmt = stmt.where(Project.owner_id == user.id)
    return list(db.scalars(stmt))


@router.get("/projects/{project_id}", response_model=ProjectResponse)
def project_detail(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _project(db, project_id, user)


@router.patch("/projects/{project_id}", response_model=ProjectResponse)
def update_project(project_id: str, body: ProjectUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = _project(db, project_id, user)
    project.name = body.name.strip()
    project.description = body.description.strip()
    _audit(db, user, "project_updated", "project", project.id)
    db.commit()
    db.refresh(project)
    return project


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = db.scalar(select(Project).where(Project.id == project_id).with_for_update())
    if project is None:
        raise HTTPException(404, "Project not found")
    if project.owner_id != user.id:
        raise HTTPException(403, "Only the project owner can delete this project")
    if db.scalar(select(Task.id).where(Task.project_id == project.id,
                                       Task.status.in_(["queued", "running"])).limit(1)):
        raise HTTPException(409, "Project cannot be deleted while tasks are queued or running")
    if db.scalar(select(ApprovalRequest.id).join(Task, Task.id == ApprovalRequest.task_id)
                 .where(Task.project_id == project.id, ApprovalRequest.decision == "pending").limit(1)):
        raise HTTPException(409, "Project cannot be deleted while approvals are pending")
    memory_service = getattr(request.app.state, "memory", None)
    if settings.memory_enabled and memory_service is None:
        raise HTTPException(503, "Project memory storage is unavailable; retry deletion when it is ready")

    base = settings.projects_dir.resolve(strict=True)
    root = Path(project.root_path)
    if not root.is_absolute() or root.parent != settings.projects_dir or root.name != project.id:
        raise HTTPException(409, "Project repository path is outside managed project storage")
    if root.is_symlink():
        raise HTTPException(409, "Project repository path cannot be a symbolic link")
    try:
        resolved = root.resolve(strict=True)
    except FileNotFoundError:
        resolved = root
    if resolved.parent != base or (root.exists() and not root.is_dir()):
        raise HTTPException(409, "Project repository path is outside managed project storage")
    version_base = settings.storage_root / "versions"
    version_root = version_base / project.id
    cleanup_targets = [(root, settings.projects_dir / f".deleting-{project.id}-{uuid.uuid4().hex}")]
    if version_root.exists() or version_root.is_symlink():
        if version_root.is_symlink() or not version_root.is_dir():
            raise HTTPException(409, "Project version storage is not a managed directory")
        if version_base.resolve(strict=True) != settings.storage_root.resolve(strict=True) / "versions":
            raise HTTPException(409, "Project version storage is outside managed storage")
        if version_root.resolve(strict=True).parent != version_base.resolve(strict=True):
            raise HTTPException(409, "Project version storage is outside managed storage")
        cleanup_targets.append((version_root, version_base / f".deleting-{project.id}-{uuid.uuid4().hex}"))
    moved: list[tuple[Path, Path]] = []
    try:
        for source, staged in cleanup_targets:
            if source.exists():
                os.replace(source, staged)
                moved.append((source, staged))
        _audit(db, user, "project_deleted", "project", project.id, {"name": project.name})
        db.delete(project)
        db.commit()
    except Exception:
        db.rollback()
        for source, staged in reversed(moved):
            try:
                os.replace(staged, source)
            except OSError:
                log.exception("Could not restore project data after failed deletion", extra={"project_id": project.id})
        raise HTTPException(500, "Project deletion could not be completed") from None
    for _source, staged in moved:
        try:
            shutil.rmtree(staged)
        except OSError:
            log.exception("Project database record deleted but repository cleanup failed", extra={"project_id": project_id})
            raise HTTPException(500, "Project record was deleted, but stored project data cleanup failed; contact support") from None
    if memory_service is not None:
        try:
            memory_service.delete_project(project.owner_id, project.id)
        except Exception as exc:
            log.exception("Project deleted but project memory cleanup failed (%s)", type(exc).__name__,
                          extra={"project_id": project_id})
            raise HTTPException(500, "Project was deleted, but its memory cleanup failed; contact support") from None
    return None


@router.patch("/users/me")
def update_profile(full_name: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not full_name.strip() or len(full_name) > 160:
        raise HTTPException(422, "Full name must be between 1 and 160 characters")
    user.full_name = full_name.strip()
    _audit(db, user, "profile_updated", "user", user.id)
    db.commit()
    return {"id": user.id, "full_name": user.full_name, "email": user.email, "role": user.role}


@router.get("/projects/{project_id}/repository/files")
def repository_files(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = _project(db, project_id, user)
    rows = list_files(Path(project.root_path))
    existing = {row.path: row for row in db.scalars(select(ProjectFileMetadata).where(ProjectFileMetadata.project_id == project.id))}
    paths = {str(row["path"]) for row in rows}
    for row in rows:
        relative = str(row["path"])
        path = project_file(Path(project.root_path), relative)
        digest = _sha256_file(path)
        entry = existing.get(relative)
        if entry is None:
            db.add(ProjectFileMetadata(project_id=project.id, path=relative, size_bytes=int(row["size"]), sha256=digest))
        else:
            entry.size_bytes, entry.sha256 = int(row["size"]), digest
    for relative, entry in existing.items():
        if relative not in paths:
            db.delete(entry)
    db.commit()
    return {"files": rows}


@router.get("/projects/{project_id}/repository/file")
def repository_file(project_id: str, path: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = _project(db, project_id, user)
    return {"path": path, "content": read_file(Path(project.root_path), path)}


@router.post("/projects/{project_id}/repository/upload-zip", status_code=201)
async def upload_repository_zip(project_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = _project(db, project_id, user)
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_ZIP_UPLOAD_BYTES:
                raise HTTPException(413, "Uploaded ZIP file exceeds size limit")
        except ValueError:
            raise HTTPException(400, "Invalid Content-Length header") from None
    buffer = bytearray()
    async for chunk in request.stream():
        buffer.extend(chunk)
        if len(buffer) > MAX_ZIP_UPLOAD_BYTES:
            raise HTTPException(413, "Uploaded ZIP file exceeds size limit")
    root = Path(project.root_path)
    added = extract_repository_zip(root, bytes(buffer), operation_key=str(uuid.uuid4())[:12])
    existing = {row.path: row for row in db.scalars(select(ProjectFileMetadata).where(ProjectFileMetadata.project_id == project.id))}
    for relative in added:
        target = project_file(root, relative)
        size = target.stat().st_size
        digest = _sha256_file(target)
        entry = existing.get(relative)
        if entry is None:
            db.add(ProjectFileMetadata(project_id=project.id, path=relative, size_bytes=size, sha256=digest))
        else:
            entry.size_bytes, entry.sha256 = size, digest
    _audit(db, user, "repository_zip_uploaded", "project", project.id, details={"file_count": len(added)})
    db.commit()
    return {"uploaded_count": len(added), "files": added}


@router.get("/projects/{project_id}/tasks", response_model=list[TaskResponse])
def project_tasks(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user), limit: int = Query(100, ge=1, le=500)):
    _project(db, project_id, user)
    return list(db.scalars(select(Task).where(Task.project_id == project_id).order_by(Task.created_at.desc()).limit(limit)))


@router.get("/projects/{project_id}/git/changes")
def git_changes(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = _project(db, project_id, user)
    root = Path(project.root_path)
    if not (root / ".git").exists():
        return {"initialized": False, "changes": [], "message": "This project is not a Git repository."}
    try:
        result = subprocess.run(["git", "-C", str(root), "status", "--short"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise HTTPException(503, "Git is unavailable") from None
    if result.returncode:
        raise HTTPException(422, "Could not read repository status")
    return {"initialized": True, "changes": result.stdout.splitlines()[:500]}


@router.get("/projects/{project_id}/versions")
def project_versions(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = _project(db, project_id, user)
    root = settings.storage_root / "versions" / project.id
    if not root.exists():
        return {"versions": []}
    return {"versions": [{"id": p.name, "created_at": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat()}
                          for p in sorted(root.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True) if p.is_dir()][:100]}


@router.get("/projects/{project_id}/reports")
def project_reports(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user), limit: int = Query(50, ge=1, le=200)):
    _project(db, project_id, user)
    rows = db.scalars(select(EngineeringReport).join(Task, Task.id == EngineeringReport.task_id)
                      .where(Task.project_id == project_id).order_by(EngineeringReport.created_at.desc()).limit(limit))
    return [{"id": r.id, "task_id": r.task_id, "title": r.title, "body": r.body, "created_at": r.created_at.isoformat()} for r in rows]


@router.get("/admin/agent-sessions")
def agent_sessions(db: Session = Depends(get_db), user: User = Depends(current_user), limit: int = Query(100, ge=1, le=500)):
    owned_tasks = select(Task.id).join(Project, Project.id == Task.project_id).where(Project.owner_id == user.id)
    rows = db.scalars(select(AgentSession).where(AgentSession.task_id.in_(owned_tasks)).order_by(AgentSession.started_at.desc()).limit(limit))
    return [{"id": s.id, "task_id": s.task_id, "provider": s.provider, "status": s.status,
             "correlation_id": s.correlation_id, "summary": s.summary, "started_at": s.started_at.isoformat(),
             "finished_at": s.finished_at.isoformat() if s.finished_at else None} for s in rows]


@router.get("/admin/model-calls")
def model_calls(db: Session = Depends(get_db), user: User = Depends(current_user), limit: int = Query(100, ge=1, le=500)):
    owned_tasks = select(Task.id).join(Project, Project.id == Task.project_id).where(Project.owner_id == user.id)
    rows = db.scalars(select(ModelCall).where(ModelCall.task_id.in_(owned_tasks)).order_by(ModelCall.created_at.desc()).limit(limit))
    return [{"id": r.id, "task_id": r.task_id, "provider": r.provider, "model": r.model,
             "operation": r.operation, "succeeded": r.succeeded, "duration_ms": r.duration_ms,
             "prompt_tokens": r.prompt_tokens, "completion_tokens": r.completion_tokens,
             "total_tokens": r.total_tokens, "cost_usd": r.cost_usd,
             "error_type": r.error_type, "created_at": r.created_at.isoformat()} for r in rows]


@router.post("/projects/{project_id}/versions/{version_id}/rollback")
def rollback_version(project_id: str, version_id: str, db: Session = Depends(get_db), reviewer: User = Depends(current_user)):
    project = _project(db, project_id, reviewer)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", version_id):
        raise HTTPException(400, "Invalid version identifier")
    root = Path(project.root_path)
    backup_root = settings.storage_root / "versions" / project.id
    snapshot = backup_root / version_id
    if not snapshot.is_dir() or backup_root.resolve() not in snapshot.resolve().parents:
        raise HTTPException(404, "Version not found")
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    # Capture current contents as a compensating version before restoring the requested state.
    current = {path: (project_file(root, path).read_text(encoding="utf-8") if project_file(root, path).is_file() else "") for path in manifest}
    undo = apply_approved_files(root, current, backup_root, "rollback")
    try:
        restore_snapshot(root, snapshot)
    except Exception:
        restore_snapshot(root, undo)
        raise HTTPException(422, "Could not restore requested version") from None
    _audit(db, reviewer, "project_version_rolled_back", "project", project.id, {"version_id": version_id, "undo_version": undo.name})
    db.commit()
    return {"project_id": project.id, "restored_version": version_id, "undo_version": undo.name}


@router.post("/projects/{project_id}/tasks", response_model=TaskResponse, status_code=202)
def create_task(project_id: str, body: TaskCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    project = _project(db, project_id, user)
    task = Task(project_id=project.id, created_by=user.id, title=redact_sensitive(body.title.strip()), description=redact_sensitive(body.description.strip()), status="queued", plan=[])
    db.add(task)
    db.flush()
    db.add(AgentEvent(task_id=task.id, kind="queued", message="Task queued for agent analysis.", payload={}))
    _audit(db, user, "task_created", "task", task.id, {"project_id": project.id})
    db.commit()
    db.refresh(task)
    return task


@router.get("/tasks/{task_id}", response_model=TaskResponse)
def task_detail(task_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _task(db, task_id, user)


@router.get("/tasks/{task_id}/events")
def task_events(task_id: str, after_id: int = Query(0, ge=0), db: Session = Depends(get_db), user: User = Depends(current_user)):
    _task(db, task_id, user)
    events = db.scalars(select(AgentEvent).where(AgentEvent.task_id == task_id, AgentEvent.id > after_id).order_by(AgentEvent.id).limit(500))
    return [{"id": e.id, "kind": e.kind, "message": e.message, "payload": e.payload, "created_at": e.created_at.isoformat()} for e in events]


@router.get("/tasks/{task_id}/report")
def task_report(task_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    task = _task(db, task_id, user)
    runs = db.scalars(select(TestRun).where(TestRun.task_id == task.id).order_by(TestRun.created_at.desc()).limit(20))
    return {"task_id": task.id, "status": task.status, "summary": task.result,
            "plan": task.plan, "tests": [{"status": r.status, "exit_code": r.exit_code,
                                             "output": r.output, "created_at": r.created_at.isoformat()} for r in runs]}


@router.post("/tasks/{task_id}/tests", status_code=202)
def run_project_tests(task_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    task = _task(db, task_id, user)
    test = TestRun(task_id=task.id, status="queued", output="Queued for isolated worker execution.")
    db.add(test)
    db.flush()
    db.add(AgentEvent(task_id=task.id, kind="manual_test_queued", message="Manual project test run queued for the isolated worker.", payload={"test_run_id": test.id}))
    _audit(db, user, "sandbox_tests_queued", "test_run", test.id, {"task_id": task.id})
    db.commit()
    db.refresh(test)
    return {"id": test.id, "task_id": task.id, "status": test.status}


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    task = _task(db, task_id, user)
    if task.status in {"completed", "failed", "cancelled"}:
        raise HTTPException(409, "Task is already terminal")
    task.status = "cancelled"
    db.add(AgentEvent(task_id=task.id, kind="cancelled", message="Cancellation requested.", payload={}))
    _audit(db, user, "task_cancelled", "task", task.id)
    db.commit()
    return {"id": task.id, "status": task.status}


@router.websocket("/tasks/{task_id}/stream")
async def task_stream(websocket: WebSocket, task_id: str):
    redis_client = None
    pubsub = None
    await websocket.accept()
    try:
        hello = await asyncio.wait_for(websocket.receive_json(), timeout=8)
        socket_token = str(hello.get("access_token", ""))
        claims = decode_token(socket_token, settings.jwt_secret)
        db = SessionLocal()
        try:
            user = db.get(User, claims.get("sub"))
            if db.get(RevokedToken, token_identifier(socket_token, claims)) is not None:
                await websocket.close(code=4401)
                return
            task = db.get(Task, task_id)
            project = db.get(Project, task.project_id) if task else None
            if not user or not user.active or not task or not project or project.owner_id != user.id:
                await websocket.close(code=4403)
                return
        finally:
            db.close()
        try:
            from redis.asyncio import Redis as AsyncRedis
            redis_client = AsyncRedis.from_url(settings.redis_url, socket_connect_timeout=2, decode_responses=True)
            pubsub = redis_client.pubsub()
            await pubsub.subscribe(f"agent:task:{task_id}")
        except Exception as exc:
            log.warning("Task stream Redis subscription unavailable (%s); using persisted event polling", type(exc).__name__)
            if pubsub is not None:
                await pubsub.aclose()
            if redis_client is not None:
                await redis_client.aclose()
            pubsub = redis_client = None
        last_id = 0
        while True:
            if pubsub is not None:
                try:
                    await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.8)
                except Exception as exc:
                    log.warning("Task stream Redis notification failed (%s); using persisted event polling", type(exc).__name__)
                    await pubsub.aclose()
                    await redis_client.aclose()
                    pubsub = redis_client = None
            else:
                await asyncio.sleep(0.8)
            db = SessionLocal()
            try:
                task = db.get(Task, task_id)
                rows = list(db.scalars(select(AgentEvent).where(AgentEvent.task_id == task_id, AgentEvent.id > last_id).order_by(AgentEvent.id).limit(100)))
                status = task.status if task else "missing"
                events = [{"id": row.id, "kind": row.kind, "message": row.message, "payload": row.payload, "created_at": row.created_at.isoformat()} for row in rows]
            finally:
                db.close()
            for event in events:
                await websocket.send_json(event)
                last_id = event["id"]
            if status in {"completed", "failed", "cancelled", "awaiting_approval", "missing"}:
                await websocket.send_json({"kind": "status", "status": status})
                return
    except (WebSocketDisconnect, asyncio.TimeoutError, ValueError, KeyError):
        await websocket.close(code=4401)
    finally:
        if pubsub is not None:
            await pubsub.aclose()
        if redis_client is not None:
            await redis_client.aclose()


@router.get("/approvals")
def approvals(db: Session = Depends(get_db), user: User = Depends(current_user), pending_only: bool = True, limit: int = Query(100, ge=1, le=500)):
    stmt = select(ApprovalRequest).join(Task, Task.id == ApprovalRequest.task_id).join(Project, Project.id == Task.project_id).where(Project.owner_id == user.id).order_by(ApprovalRequest.created_at.desc()).limit(limit)
    if pending_only:
        stmt = stmt.where(ApprovalRequest.decision == "pending")
    rows = db.scalars(stmt)
    return [{"id": a.id, "task_id": a.task_id, "project_id": task.project_id, "requested_by": a.requested_by,
             "action": a.action, "details": a.details, "decision": a.decision,
             "created_at": a.created_at.isoformat()} for a in rows
            for task in [db.get(Task, a.task_id)] if task is not None]


@router.post("/approvals/{approval_id}/decision")
def decide_approval(approval_id: str, body: ApprovalDecision, db: Session = Depends(get_db), reviewer: User = Depends(current_user)):
    # Keep the row lock until the filesystem mutation and decision commit finish.
    # A concurrent reviewer will observe the committed decision after acquiring this lock.
    approval = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == approval_id).with_for_update())
    if not approval:
        raise HTTPException(404, "Approval request not found")
    if approval.decision != "pending":
        raise HTTPException(409, "Approval has already been decided")
    task = db.get(Task, approval.task_id)
    project = db.get(Project, task.project_id) if task else None
    if not task or not project:
        raise HTTPException(404, "Associated task or project not found")
    if project.owner_id != reviewer.id:
        raise HTTPException(403, "Only the project owner can decide this approval")
    if task.status != "awaiting_approval" or approval.action != "apply_code_changes":
        raise HTTPException(409, "Approval is no longer actionable")
    operation = db.scalar(select(ApprovalOperation).where(
        ApprovalOperation.approval_id == approval.id).with_for_update())
    if body.decision == "approved":
        files = approval.details.get("files", {})
        if not isinstance(files, dict) or not files:
            raise HTTPException(422, "Approval does not contain a valid file change set")
        if approval.details.get("tests", {}).get("passed") is not True:
            raise HTTPException(409, "Changes cannot be applied until isolated sandbox tests pass")
        try:
            from ..approval_operations import execute_approval
            execute_approval(db, approval, reviewer, task, project, files, body.note)
        except RuntimeError as exc:
            db.rollback()
            if "already decided" in str(exc).lower():
                raise HTTPException(409, "Approval has already been decided") from None
            log.exception("Recoverable approval operation could not complete", extra={"approval_id": approval.id})
            raise HTTPException(503, "Approval operation was recorded but could not be completed; recovery will retry") from None
        except Exception as exc:
            db.rollback()
            log.error("Approval operation failed (%s)", type(exc).__name__, extra={"approval_id": approval.id})
            raise HTTPException(503, "Could not apply approved changes; the recoverable operation can be retried") from None
        return {"id": approval.id, "decision": "approved", "task_status": "completed"}
    else:
        if operation and operation.state in {"prepared", "applied"}:
            raise HTTPException(409, "An approved filesystem operation is being recovered; rejection is no longer available")
        approval.decision = "rejected"
        task.status = "failed"
        task.result += "\nHuman reviewer rejected the proposed changes; they were not applied."
    approval.decided_by = reviewer.id
    approval.decision_note = body.note
    approval.decided_at = datetime.now(timezone.utc)
    db.add(ApprovalDecisionRecord(approval_id=approval.id, decided_by=reviewer.id,
                            decision=approval.decision, note=body.note))
    db.add(AgentEvent(task_id=task.id, kind="approval_decided", message=f"Change request {approval.decision}.", payload={"approval_id": approval.id}))
    _audit(db, reviewer, "approval_decided", "approval", approval.id, {"decision": approval.decision})
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(503, "Approval decision could not be recorded; no project files were changed") from None
    return {"id": approval.id, "decision": approval.decision, "task_status": task.status}


@router.get("/analytics/performance")
def performance(db: Session = Depends(get_db), user: User = Depends(current_user)):
    task_ids = select(Task.id).join(Project, Project.id == Task.project_id)
    task_ids = task_ids.where(Project.owner_id == user.id)
    counts = db.execute(select(Task.status, func.count()).where(Task.id.in_(task_ids)).group_by(Task.status)).all()
    tests = list(db.scalars(select(TestRun).where(TestRun.task_id.in_(task_ids)).order_by(TestRun.created_at.desc()).limit(50)))
    average_score = db.scalar(select(func.avg(PerformanceEvaluation.score)).where(PerformanceEvaluation.task_id.in_(task_ids)))
    return {"tasks_by_status": {status: count for status, count in counts},
            "average_evaluation_score": float(average_score) if average_score is not None else None,
            "test_runs": [{"status": x.status, "exit_code": x.exit_code, "duration_seconds": x.duration_seconds, "created_at": x.created_at.isoformat()} for x in tests]}


@router.get("/audit")
def audit_logs(db: Session = Depends(get_db), user: User = Depends(current_user), limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    rows = db.scalars(select(AuditLog).where(AuditLog.actor_id == user.id).order_by(AuditLog.created_at.desc()).offset(offset).limit(limit))
    return [{"id": x.id, "actor_id": x.actor_id, "project_id": x.project_id, "task_id": x.task_id,
             "action": x.action, "entity_type": x.entity_type, "entity_id": x.entity_id,
             "details": x.details, "created_at": x.created_at.isoformat()} for x in rows]


@router.get("/observations")
def observations(db: Session = Depends(get_db), user: User = Depends(current_user),
                 project_id: str | None = None, limit: int = Query(100, ge=1, le=500)):
    stmt = select(AgentIncident).where(AgentIncident.user_id == user.id)
    if project_id:
        _project(db, project_id, user)
        stmt = stmt.where(AgentIncident.project_id == project_id)
    rows = list(db.scalars(stmt.order_by(AgentIncident.created_at.desc()).limit(limit)))
    return [{"id": row.id, "project_id": row.project_id, "task_id": row.task_id,
             "category": row.category, "severity": row.severity, "stage": row.stage,
             "summary": row.summary, "evidence": row.evidence, "created_at": row.created_at.isoformat()}
            for row in rows]


@router.get("/improvements/patterns")
def improvement_patterns(db: Session = Depends(get_db), user: User = Depends(current_user),
                         project_id: str | None = None):
    stmt = select(AgentIncident).where(AgentIncident.user_id == user.id)
    if project_id:
        _project(db, project_id, user)
        stmt = stmt.where(AgentIncident.project_id == project_id)
    rows = db.scalars(stmt)
    return recurring_patterns([{"user_id": row.user_id, "task_id": row.task_id, "category": row.category}
                               for row in rows])


@router.get("/settings/provider")
def provider_settings(_user: User = Depends(current_user)):
    return {"provider": settings.llm_provider, "model": settings.llm_model, "api_key_configured": bool(settings.llm_api_key)}


@router.get("/healthcare-demo")
def healthcare_demo_status():
    enabled = _healthcare_enabled()
    return {"enabled": enabled, "label": "Synthetic educational environment only", "clinical_use": False}


@router.post("/healthcare/seed", status_code=201)
def seed_synthetic_data(db: Session = Depends(get_db), admin: User = Depends(current_user)):
    _require_healthcare_demo()
    seeds = [("SYNTHETIC-DOC-001", "General practice"), ("SYNTHETIC-DOC-002", "Pediatrics")]
    for name, specialty in seeds:
        if not db.scalar(select(HealthcareDoctor.id).where(HealthcareDoctor.display_name == name,
                                                           HealthcareDoctor.owner_id == admin.id)):
            db.add(HealthcareDoctor(display_name=name, specialty=specialty, owner_id=admin.id))
    patient_name = "SYNTHETIC-PATIENT-001"
    if not db.scalar(select(HealthcarePatient.id).where(HealthcarePatient.display_name == patient_name, HealthcarePatient.owner_id == admin.id)):
        db.add(HealthcarePatient(owner_id=admin.id, display_name=patient_name, age=34))
    _audit(db, admin, "synthetic_demo_seeded", "healthcare_demo", "synthetic-seed")
    db.commit()
    return {"patients": 1, "doctors": len(seeds), "data_type": "synthetic"}


def _healthcare_enabled() -> bool:
    import os
    return (os.environ.get("HEALTHCARE_DEMO_ENABLED", "false").lower() in {"true", "1", "yes"}
            and os.environ.get("USE_SYNTHETIC_PATIENT_DATA", "false").lower() in {"true", "1", "yes"}
            and os.environ.get("REAL_PATIENT_DATA_ENABLED", "false").lower() not in {"true", "1", "yes"})


def _require_healthcare_demo() -> None:
    if not _healthcare_enabled():
        raise HTTPException(404, "Synthetic healthcare demonstration is disabled")


def _synthetic_label(value: str) -> bool:
    return bool(re.fullmatch(r"SYNTHETIC-[A-Za-z0-9_-]{1,40}", value))


@router.get("/healthcare/patients")
def patients(db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_healthcare_demo()
    stmt = select(HealthcarePatient)
    stmt = stmt.where(HealthcarePatient.owner_id == user.id)
    return [{"id": p.id, "display_name": p.display_name, "age": p.age, "created_at": p.created_at.isoformat()} for p in db.scalars(stmt)]


@router.patch("/healthcare/patients/{patient_id}")
def update_synthetic_patient(patient_id: str, body: PatientCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_healthcare_demo()
    if not _synthetic_label(body.display_name):
        raise HTTPException(422, "Use an explicitly synthetic label; real patient data is prohibited")
    patient = db.get(HealthcarePatient, patient_id)
    if not patient or patient.owner_id != user.id:
        raise HTTPException(404, "Synthetic patient not found")
    patient.display_name = body.display_name
    patient.age = body.age
    _audit(db, user, "synthetic_patient_updated", "demo_patient", patient.id)
    db.commit()
    return {"id": patient.id, "display_name": patient.display_name, "age": patient.age}


@router.post("/healthcare/patients", status_code=201)
def register_synthetic_patient(body: PatientCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_healthcare_demo()
    if not _synthetic_label(body.display_name):
        raise HTTPException(422, "Use an explicitly synthetic label such as SYNTHETIC-001; real patient data is prohibited")
    patient = HealthcarePatient(owner_id=user.id, display_name=body.display_name, age=body.age)
    db.add(patient)
    db.flush()
    _audit(db, user, "synthetic_patient_registered", "demo_patient", patient.id)
    db.commit()
    return {"id": patient.id, "display_name": patient.display_name, "age": patient.age}


@router.get("/healthcare/doctors")
def doctors(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    _require_healthcare_demo()
    rows = db.scalars(select(HealthcareDoctor).where(HealthcareDoctor.active.is_(True),
                              HealthcareDoctor.owner_id == _user.id))
    return [{"id": d.id, "display_name": d.display_name, "specialty": d.specialty} for d in rows]


@router.post("/healthcare/doctors", status_code=201)
def add_synthetic_doctor(body: DoctorCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_healthcare_demo()
    if not _synthetic_label(body.display_name):
        raise HTTPException(422, "Use an explicitly synthetic label; real personal data is prohibited")
    doctor = HealthcareDoctor(display_name=body.display_name, specialty=body.specialty, owner_id=user.id)
    db.add(doctor)
    db.flush()
    _audit(db, user, "synthetic_doctor_added", "demo_doctor", doctor.id)
    db.commit()
    return {"id": doctor.id, "display_name": doctor.display_name, "specialty": doctor.specialty}


@router.patch("/healthcare/doctors/{doctor_id}")
def update_synthetic_doctor(doctor_id: str, body: DoctorCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_healthcare_demo()
    if not _synthetic_label(body.display_name):
        raise HTTPException(422, "Use an explicitly synthetic label; real personal data is prohibited")
    doctor = db.get(HealthcareDoctor, doctor_id)
    if not doctor or doctor.owner_id != user.id:
        raise HTTPException(404, "Doctor not found")
    doctor.display_name = body.display_name
    doctor.specialty = body.specialty
    _audit(db, user, "synthetic_doctor_updated", "demo_doctor", doctor.id)
    db.commit()
    return {"id": doctor.id, "display_name": doctor.display_name, "specialty": doctor.specialty}


@router.get("/healthcare/appointments")
def list_appointments(db: Session = Depends(get_db), user: User = Depends(current_user), limit: int = Query(100, ge=1, le=500)):
    _require_healthcare_demo()
    stmt = select(HealthcareAppointment).join(HealthcarePatient, HealthcarePatient.id == HealthcareAppointment.patient_id).order_by(HealthcareAppointment.starts_at.desc()).limit(limit)
    stmt = stmt.where(HealthcarePatient.owner_id == user.id)
    return [{"id": a.id, "patient_id": a.patient_id, "doctor_id": a.doctor_id,
             "starts_at": a.starts_at.isoformat(), "status": a.status} for a in db.scalars(stmt)]


@router.get("/healthcare/appointments/availability")
def appointment_availability(doctor_id: str, starts_at: datetime, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    _require_healthcare_demo()
    if starts_at.tzinfo is None:
        raise HTTPException(422, "starts_at must include a timezone")
    doctor = db.get(HealthcareDoctor, doctor_id)
    if not doctor or not doctor.active or doctor.owner_id != _user.id:
        raise HTTPException(404, "Doctor not found")
    booked = db.scalar(select(HealthcareAppointment.id).where(HealthcareAppointment.doctor_id == doctor_id,
        HealthcareAppointment.starts_at == starts_at, HealthcareAppointment.status == "booked"))
    return {"available": booked is None, "starts_at": starts_at.isoformat()}


@router.post("/healthcare/appointments", status_code=201)
def book_appointment(body: AppointmentCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_healthcare_demo()
    if body.starts_at.tzinfo is None:
        raise HTTPException(422, "starts_at must include a timezone")
    patient = db.get(HealthcarePatient, body.patient_id)
    if not patient or patient.owner_id != user.id:
        raise HTTPException(404, "Synthetic patient not found")
    doctor = db.get(HealthcareDoctor, body.doctor_id)
    if not doctor or not doctor.active or doctor.owner_id != user.id:
        raise HTTPException(404, "Doctor not found")
    if db.scalar(select(HealthcareAppointment.id).where(HealthcareAppointment.doctor_id == body.doctor_id,
        HealthcareAppointment.starts_at == body.starts_at, HealthcareAppointment.status == "booked")):
        raise HTTPException(409, "Appointment slot is already booked")
    appointment = HealthcareAppointment(patient_id=patient.id, doctor_id=doctor.id, starts_at=body.starts_at)
    db.add(appointment)
    try:
        db.flush()
        _audit(db, user, "synthetic_appointment_booked", "demo_appointment", appointment.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Appointment slot is already booked") from None
    return {"id": appointment.id, "starts_at": appointment.starts_at.isoformat(), "status": appointment.status}


@router.delete("/healthcare/appointments/{appointment_id}")
def cancel_appointment(appointment_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_healthcare_demo()
    appointment = db.get(HealthcareAppointment, appointment_id)
    if not appointment:
        raise HTTPException(404, "Appointment not found")
    patient = db.get(HealthcarePatient, appointment.patient_id)
    if not patient or patient.owner_id != user.id:
        raise HTTPException(404, "Appointment not found")
    appointment.status = "cancelled"
    _audit(db, user, "synthetic_appointment_cancelled", "demo_appointment", appointment.id)
    db.commit()
    return {"id": appointment.id, "status": appointment.status}


@router.post("/memory", status_code=201)
def save_memory(body: dict[str, Any], request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    memory = getattr(request.app.state, "memory", None)
    if memory is None:
        raise HTTPException(503, "Persistent memory is not ready")
    content = body.get("content")
    memory_type = body.get("memory_type", "episodic")
    if not isinstance(content, str) or not content.strip() or memory_type not in {"working", "episodic", "semantic", "procedural"}:
        raise HTTPException(422, "Valid content and memory_type are required")
    metadata = body.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise HTTPException(422, "Memory metadata must be an object")
    if contains_sensitive_value(content) or contains_sensitive_value(json.dumps(metadata, default=str)):
        raise HTTPException(422, "Memory content appears to contain a secret; remove it before saving")
    if metadata.get("project_id") is not None:
        _project(db, str(metadata["project_id"]), user)
    if metadata.get("task_id") is not None:
        task = _task(db, str(metadata["task_id"]), user)
        if metadata.get("project_id") not in (None, task.project_id):
            raise HTTPException(422, "Memory task does not belong to the selected project")
        metadata = {**metadata, "project_id": task.project_id}
    record = memory.remember(memory_type, content, {**metadata, "user_id": user.id})
    return {"id": str(record.id), "memory_type": record.memory_type, "vector_status": record.vector_status}


@router.get("/memory/search")
def search_memory(query: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user),
                  limit: int = Query(5, ge=1, le=20), project_id: str | None = None):
    memory = getattr(request.app.state, "memory", None)
    if memory is None:
        raise HTTPException(503, "Persistent memory is not ready")
    if project_id:
        _project(db, project_id, user)
    results = memory.search(query, limit=limit, user_id=user.id, project_id=project_id)
    return [{"id": str(row.record.id), "memory_type": row.record.memory_type, "content": row.record.content,
             "metadata": row.record.metadata, "similarity": row.similarity} for row in results]
