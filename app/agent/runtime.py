"""Persisted task execution wrapper around the LangGraph agent."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select

from ..config import settings
from ..db import SessionLocal
from ..models import (AgentEvent, AgentSession, ApprovalRequest, AuditLog, Bug, Correction,
                      EngineeringReport, MemoryRetrievalEvent, PerformanceEvaluation,
                      Project, Task, TaskStep, TestCase, TestRun)
from ..repository import change_diff
from ..sandbox import DockerSandbox
from ..cache import publish_task_event
from ..memory.service import MemoryService
from ..agents.orchestrator_agent.checkpoint_manager import CheckpointManager
from ..agents.orchestrator_agent.execution_manager import ExecutionManager
from ..self_improvement.runtime import active_config
from .graph import build_graph
from .providers import ProviderUnavailable, configured_provider
from .context import current_task_id

log = logging.getLogger(__name__)


def run_task(task_id: str, memory: MemoryService | None = None) -> None:
    db = SessionLocal()
    context_token = current_task_id.set(task_id)
    session_id: str | None = None
    try:
        task = db.get(Task, task_id)
        if not task or task.status == "cancelled":
            return
        project = db.get(Project, task.project_id)
        if not project:
            task.status = "failed"
            task.result = "Project no longer exists."
            db.commit()
            return
        task.status = "running"
        provider = configured_provider()
        session_record = db.scalar(select(AgentSession).where(AgentSession.task_id == task.id,
                                                              AgentSession.status == "running")
                                   .order_by(AgentSession.started_at.desc()).limit(1))
        if session_record is None:
            session_record = AgentSession(task_id=task.id, provider=provider.name, status="running", correlation_id=task.id)
            db.add(session_record)
            db.commit()
        session_id = session_record.id
        step_order = db.scalar(select(func.max(TaskStep.step_order)).where(TaskStep.task_id == task_id)) or 0

        def emit(kind: str, message: str, payload: dict) -> None:
            nonlocal step_order
            session = SessionLocal()
            try:
                active = session.get(Task, task_id)
                if not active or active.status == "cancelled":
                    raise RuntimeError("Task cancelled")
                step_order += 1
                payload = {**payload, "provider": provider.name,
                           "model": getattr(provider, "_model", "") or provider.name}
                event = AgentEvent(task_id=task_id, kind=kind, message=message[:4000], payload=payload)
                session.add(event)
                step_status = "running" if kind.endswith("_started") else "failed" if kind.endswith("_failed") else "completed"
                session.add(TaskStep(task_id=task_id, step_order=step_order, name=kind[:100], status=step_status, details=payload))
                session.commit()
                publish_task_event(task_id, {"id": event.id, "kind": kind, "message": message[:4000], "payload": payload})
            finally:
                session.close()

        checkpoint_manager = CheckpointManager(task_id)
        sandbox = DockerSandbox(timeout_seconds=active_config("tool.sandbox_timeout_seconds", settings.sandbox_timeout))
        graph = ExecutionManager(task_id, provider, sandbox, emit,
                                 checkpoint_manager, max_corrections=active_config("workflow.max_corrections", settings.agent_max_corrections),
                                 graph_builder=build_graph).build()
        resume_state = checkpoint_manager.restore(task)
        relevant_memories = []
        if not resume_state and memory is not None:
            try:
                relevant_memories = [row for row in memory.search(task.description, limit=10, user_id=project.owner_id)
                                     if row.record.metadata.get("user_id") == project.owner_id
                                     and row.record.metadata.get("project_id") in (None, project.id)]
                db.add_all([MemoryRetrievalEvent(user_id=project.owner_id, task_id=task.id,
                                                 memory_id=str(row.record.id), similarity=row.similarity)
                            for row in relevant_memories])
                db.commit()
            except Exception as exc:
                db.rollback()
                emit("memory_warning", f"Memory retrieval unavailable ({type(exc).__name__}).", {})
        augmented_request = resume_state.get("request", task.description)
        if not resume_state and relevant_memories:
            augmented_request += "\n\nRelevant persisted lessons from this user's/project's prior work:\n" + "\n".join(
                f"- {row.record.content[:1000]}" for row in relevant_memories[:5])
        initial_state = {
            **resume_state,
            "task_id": task.id,
            "title": task.title,
            "request": augmented_request,
            "project_root": project.root_path,
            "correction_round": int(resume_state.get("correction_round", 0)),
            "_resume_at": resume_state.get("_resume_at", "analyze"),
        }
        task.checkpoint = initial_state
        task.checkpoint_node = initial_state["_resume_at"]
        db.commit()

        state = graph.invoke(initial_state)
        task = db.get(Task, task_id)
        if not task or task.status == "cancelled":
            return
        task.plan = state.get("plan", [])
        task.result = state.get("report", "Execution ended without a report.")[:20_000]
        task.checkpoint = {}
        task.checkpoint_node = None
        changes = state.get("candidate_files", {})
        test_result = state.get("tests", {})
        if test_result and test_result.get("status") != "skipped":
            test_run = TestRun(task_id=task.id,
                           status=test_result.get("status", "failed"),
                           exit_code=test_result.get("exit_code"), output=str(test_result.get("output", ""))[-20_000:],
                           duration_seconds=int(test_result.get("duration_seconds", 0)))
            db.add(test_run)
            db.flush()
            db.add(TestCase(test_run_id=test_run.id, name="project test suite", outcome=test_run.status,
                            details={"exit_code": test_run.exit_code, "duration_seconds": test_run.duration_seconds}))
            if test_result.get("available") and not test_result.get("passed"):
                db.add(Bug(project_id=project.id, task_id=task.id, summary="Automated test suite failed during agent verification",
                           severity="medium", evidence={"output": str(test_result.get("output", ""))[-5000:]}))
        correction_round = int(state.get("correction_round", 0))
        if correction_round:
            db.add(Correction(task_id=task.id, correction_round=correction_round,
                              verified=bool(test_result.get("passed")),
                              details={"tests_passed": bool(test_result.get("passed")), "candidate_file_count": len(changes)}))
        if (changes and test_result.get("passed") is True
                and state.get("final_status") == "awaiting_approval"
                and state.get("needs_approval") is True):
            root = Path(project.root_path)
            approval = ApprovalRequest(
                task_id=task.id,
                requested_by=task.created_by,
                action="apply_code_changes",
                details={"files": changes, "diff": change_diff(root, changes), "tests": state.get("tests", {})},
            )
            db.add(approval)
            db.flush()
            db.add(AgentEvent(task_id=task.id, kind="approval_requested", message="Code changes are ready for review; they have not been applied.", payload={"approval_id": approval.id}))
            task.status = "awaiting_approval"
        else:
            task.status = state.get("final_status", "failed")
        db.add(AuditLog(actor_id=task.created_by, action="agent_task_finished", entity_type="task", entity_id=task.id,
                        project_id=project.id, task_id=task.id, details={"status": task.status}))
        score = 1.0 if test_result.get("passed") else (0.45 if test_result.get("status") == "skipped" else 0.2)
        db.add(PerformanceEvaluation(task_id=task.id, score=score, dimensions={
            "sandbox_tests": test_result.get("status", "not_run"),
            "correction_rounds": correction_round, "candidate_files": len(changes),
            "human_approval_required": bool(changes),
        }))
        if session_id:
            session_row = db.get(AgentSession, session_id)
            if session_row:
                session_row.status = task.status
                session_row.summary = task.result[:4000]
                session_row.finished_at = datetime.now(timezone.utc)
        report = db.scalar(select(EngineeringReport).where(EngineeringReport.task_id == task.id))
        if report is None:
            db.add(EngineeringReport(task_id=task.id, title=task.title, body=task.result[:20_000]))
        else:
            report.body = task.result[:20_000]
        db.commit()
        if memory is not None:
            try:
                # Keep the project row locked while writing cross-store memory. Deletion either
                # waits and removes that memory, or wins first and prevents a stale reinsert.
                with SessionLocal() as memory_gate:
                    active_project = memory_gate.scalar(select(Project).where(Project.id == project.id).with_for_update())
                    if active_project is not None:
                        memory.remember("episodic", f"Task: {task.title}\nRequest: {task.description[:2000]}\nOutcome: {task.result[:3000]}",
                                        {"user_id": project.owner_id, "project_id": project.id, "task_id": task.id, "status": task.status})
            except Exception as exc:
                log.exception("Could not persist task lesson", extra={"task_id": task_id})
                session = SessionLocal()
                try:
                    session.add(AgentEvent(task_id=task_id, kind="memory_warning", message=f"Task completed but memory persistence failed ({type(exc).__name__}).", payload={}))
                    session.commit()
                finally:
                    session.close()
    except Exception as exc:
        db.rollback()
        task = db.get(Task, task_id)
        if task:
            task.status = ("blocked" if isinstance(exc, ProviderUnavailable) else "failed") if task.status != "cancelled" else "cancelled"
            safe_message = str(exc)[:500] if isinstance(exc, ProviderUnavailable) else f"Execution failed ({type(exc).__name__})."
            failed_stage = (task.checkpoint or {}).get("_failure", {}).get("stage") or task.checkpoint_node or "runtime"
            task.result = f"Task {task.status} at {failed_stage}: {safe_message}"[:2000]
            db.add(AgentEvent(task_id=task_id, kind="error", message=task.result,
                              payload={"stage": failed_stage, "error_type": type(exc).__name__,
                                       "status": task.status}))
            if session_id:
                session_row = db.get(AgentSession, session_id)
                if session_row:
                    session_row.status = task.status
                    session_row.summary = task.result
                    session_row.finished_at = datetime.now(timezone.utc)
            db.commit()
        log.exception("Agent task failed", extra={"task_id": task_id})
    finally:
        current_task_id.reset(context_token)
        db.close()
