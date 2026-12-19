"""Independent durable consumer for workflow events."""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import AgentEvent, Project, Task, WorkflowObserverCursor
from .observer import observe_failure


log = logging.getLogger("engineering_agent.workflow_observer")
WORKER_ID = "workflow-observer"
STOP = threading.Event()


def process_pending_events(session_factory: Callable[[], Session] = SessionLocal,
                            *, batch_size: int = 200) -> int:
    """Consume a bounded event batch; incident writes and cursor advance commit together."""
    with session_factory() as db:
        cursor = db.scalar(select(WorkflowObserverCursor).where(
            WorkflowObserverCursor.worker_id == WORKER_ID).with_for_update())
        if cursor is None:
            cursor = WorkflowObserverCursor(worker_id=WORKER_ID, last_event_id=0)
            db.add(cursor)
            db.flush()
        events = list(db.scalars(select(AgentEvent)
                                 .where(AgentEvent.id > cursor.last_event_id)
                                 .order_by(AgentEvent.id).limit(max(1, min(batch_size, 1000)))))
        if not events:
            db.commit()
            return 0
        observed = 0
        for event in events:
            payload = event.payload if isinstance(event.payload, dict) else {}
            status = str(payload.get("status", ""))[:24]
            failed = (event.kind.endswith("_failed") or event.kind == "error"
                      or status in {"failed", "blocked"})
            if not failed:
                continue
            task = db.get(Task, event.task_id)
            project = db.get(Project, task.project_id) if task else None
            if task is None or project is None:
                continue
            stage = str(payload.get("stage") or event.kind.removesuffix("_failed"))[:64]
            error_type = str(payload.get("error_type") or "StageFailure")[:120]
            observe_failure(db, user_id=project.owner_id, project_id=project.id, task_id=task.id,
                            stage=stage, status=status or "failed", error_type=error_type)
            db.flush()
            observed += 1
        cursor.last_event_id = events[-1].id
        db.commit()
        return observed


def run_worker() -> None:
    log.info("Independent workflow observer started", extra={"worker_id": WORKER_ID})

    def stop(_signum, _frame):
        STOP.set()

    signal.signal(signal.SIGTERM, stop)
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, stop)
    while not STOP.is_set():
        try:
            processed = process_pending_events()
            if processed:
                log.info("Workflow events observed", extra={"count": processed})
        except Exception as exc:
            log.exception("Workflow observer batch failed (%s)", type(exc).__name__)
        STOP.wait(1)
    log.info("Independent workflow observer stopped", extra={"worker_id": WORKER_ID})


if __name__ == "__main__":
    run_worker()
