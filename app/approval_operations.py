"""Recoverable orchestration for approval-authorized filesystem changes."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import models  # registers ORM types for standalone recovery imports
from .config import settings
from .db import SessionLocal
from .models import (AgentEvent, ApprovalDecision, ApprovalOperation, ApprovalRequest,
                     AuditLog, CodeVersion, Project, Task, User)
from .repository import apply_approved_files

log = logging.getLogger(__name__)


def _prepare(db: Session, approval: ApprovalRequest, reviewer: User, note: str) -> ApprovalOperation:
    operation = db.scalar(select(ApprovalOperation).where(
        ApprovalOperation.approval_id == approval.id).with_for_update())
    if operation is None:
        operation = ApprovalOperation(approval_id=approval.id, reviewer_id=reviewer.id,
                                      state="prepared", snapshot_name=f"approval-{approval.id}",
                                      decision_note=note)
        db.add(operation)
        db.commit()  # Durable authorization intent before mutating the project tree.
        db.refresh(operation)
    elif operation.state == "failed":
        operation.reviewer_id = reviewer.id
        operation.decision_note = note
        operation.state = "prepared"
        operation.error_type = ""
        db.commit()
    return operation


def _apply(db: Session, operation_id: str, approval_id: str, project: Project,
           task: Task, files: dict[str, str]) -> Path:
    operation = db.scalar(select(ApprovalOperation).where(
        ApprovalOperation.id == operation_id).with_for_update())
    if operation is None:
        raise RuntimeError("Approval operation journal is missing")
    backup_root = settings.storage_root / "versions" / project.id
    snapshot = backup_root / operation.snapshot_name
    if operation.state == "prepared":
        try:
            snapshot = apply_approved_files(Path(project.root_path), files, backup_root,
                                            task.id, snapshot_name=operation.snapshot_name)
        except Exception as exc:
            operation.state = "failed"
            operation.error_type = type(exc).__name__
            db.commit()
            raise
        operation.state = "applied"
        operation.error_type = ""
        db.commit()  # Recovery can now safely finish the database decision.
    elif operation.state not in {"applied", "committed"}:
        raise RuntimeError("Approval operation is not ready to apply")
    return snapshot


def _finalize(db: Session, approval_id: str, snapshot: Path) -> None:
    approval = db.scalar(select(ApprovalRequest).where(
        ApprovalRequest.id == approval_id).with_for_update())
    operation = db.scalar(select(ApprovalOperation).where(
        ApprovalOperation.approval_id == approval_id).with_for_update())
    if approval is None or operation is None:
        raise RuntimeError("Approval operation records are incomplete")
    if approval.decision != "pending":
        raise RuntimeError("Approval was already decided")
    if operation.state == "committed":
        return
    task = db.get(Task, approval.task_id)
    project = db.get(Project, task.project_id) if task else None
    reviewer = db.get(User, operation.reviewer_id)
    if not task or not project or not reviewer:
        raise RuntimeError("Approval operation references missing records")
    if task.status != "awaiting_approval":
        raise RuntimeError("Task is no longer awaiting approval")
    approval.decision = "approved"
    approval.details = {**approval.details, "snapshot": str(snapshot)}
    approval.decided_by = reviewer.id
    approval.decision_note = operation.decision_note
    approval.decided_at = datetime.now(timezone.utc)
    task.status = "completed"
    task.result = (task.result + "\nHuman reviewer approved and applied the proposed changes.")[-20_000:]
    if db.scalar(select(ApprovalDecision.id).where(ApprovalDecision.approval_id == approval.id)) is None:
        db.add(ApprovalDecision(approval_id=approval.id, decided_by=reviewer.id,
                                decision="approved", note=approval.decision_note))
    if db.scalar(select(CodeVersion.id).where(CodeVersion.approval_id == approval.id)) is None:
        db.add(CodeVersion(project_id=project.id, task_id=task.id, approval_id=approval.id,
                           snapshot_path=str(snapshot), diff=approval.details.get("diff", ""),
                           created_by=reviewer.id))
    if db.scalar(select(AgentEvent.id).where(AgentEvent.task_id == task.id,
                                              AgentEvent.kind == "approval_decided")) is None:
        db.add(AgentEvent(task_id=task.id, kind="approval_decided",
                          message="Change request approved and applied.",
                          payload={"approval_id": approval.id}))
    if db.scalar(select(AuditLog.id).where(AuditLog.action == "approval_decided",
                                           AuditLog.entity_id == approval.id)) is None:
        db.add(AuditLog(actor_id=reviewer.id, action="approval_decided", entity_type="approval",
                        entity_id=approval.id, project_id=project.id, task_id=task.id,
                        details={"decision": "approved", "recovered": True}))
    operation.state = "committed"
    operation.error_type = ""
    db.commit()


def execute_approval(db: Session, approval: ApprovalRequest, reviewer: User,
                     task: Task, project: Project, files: dict[str, str], note: str = "") -> Path:
    operation = _prepare(db, approval, reviewer, note)
    if operation.state in {"prepared", "failed"}:
        # Recheck the decision after the durable prepare commit; reject requests see the journal.
        db.refresh(approval)
        if approval.decision != "pending":
            raise RuntimeError("Approval decision changed while operation was prepared")
    snapshot = _apply(db, operation.id, approval.id, project, task, files)
    _finalize(db, approval.id, snapshot)
    return snapshot


def recover_pending_approval_operations(limit: int = 100) -> int:
    """Finish operations whose durable journal survived an API process interruption."""
    with SessionLocal() as db:
        operation_ids = list(db.scalars(select(ApprovalOperation.id).where(
            ApprovalOperation.state.in_(("prepared", "applied")))
            .order_by(ApprovalOperation.created_at).limit(limit)))
    recovered = 0
    for operation_id in operation_ids:
        try:
            with SessionLocal() as db:
                operation = db.scalar(select(ApprovalOperation).where(
                    ApprovalOperation.id == operation_id).with_for_update(skip_locked=True))
                if operation is None or operation.state not in {"prepared", "applied"}:
                    continue
                approval = db.get(ApprovalRequest, operation.approval_id)
                task = db.get(Task, approval.task_id) if approval else None
                project = db.get(Project, task.project_id) if task else None
                if not approval or not task or not project:
                    raise RuntimeError("Approval recovery references missing records")
                files = approval.details.get("files", {})
                if not isinstance(files, dict) or not files:
                    raise RuntimeError("Approval recovery has no valid file changes")
                snapshot = _apply(db, operation.id, approval.id, project, task, files)
                _finalize(db, approval.id, snapshot)
                recovered += 1
        except Exception as exc:
            log.error("Approval recovery failed (%s)", type(exc).__name__, extra={"operation_id": operation_id})
    return recovered


def pending_approval_operation_count() -> int:
    with SessionLocal() as db:
        return int(db.scalar(select(func.count()).select_from(ApprovalOperation).where(
            ApprovalOperation.state.in_(("prepared", "applied")))) or 0)
