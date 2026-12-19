"""Classify workflow failures without changing the task's control flow."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import AgentIncident


def classify_failure(stage: str, status: str, error_type: str) -> tuple[str, str, str]:
    stage = (stage or "workflow")[:64]
    error_type = (error_type or "UnknownError")[:120]
    if error_type == "ProviderUnavailable" or (stage in {"analyze", "generate", "correct"} and status == "blocked"):
        return "provider_failure", "medium", "The configured language model provider was unavailable."
    if stage in {"test", "sandbox"} or "docker" in error_type.lower() or "sandbox" in error_type.lower():
        return "sandbox_failure", "medium", "Isolated sandbox verification could not complete successfully."
    return "agent_stage_failure", "medium", f"The {stage.replace('_', ' ')} workflow stage failed."


def observe_failure(db: Session, *, user_id: str, project_id: str, task_id: str,
                    stage: str, status: str, error_type: str) -> AgentIncident:
    category, severity, summary = classify_failure(stage, status, error_type)
    existing = db.query(AgentIncident).filter_by(task_id=task_id, category=category).one_or_none()
    if existing is not None:
        return existing
    incident = AgentIncident(user_id=user_id, project_id=project_id, task_id=task_id,
                             category=category, severity=severity, stage=stage[:64], summary=summary,
                             evidence={"status": status[:24], "error_type": error_type[:120]})
    db.add(incident)
    return incident
