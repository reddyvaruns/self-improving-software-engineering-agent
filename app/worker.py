"""Database-backed background worker for durable agent tasks and sandbox execution."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from .agent.runtime import run_task
from .config import settings
from .db import SessionLocal, engine
from .memory.factory import build_memory_service
from .models import AgentEvent, AuditLog, Project, Task, TestCase, TestRun, WorkerHeartbeat
from .sandbox import DockerSandbox
from .redaction import redact_sensitive
from .testing import test_command

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("engineering_agent.worker")
WORKER_ID = os.environ.get("WORKER_ID", "worker-" + uuid.uuid4().hex[:12])
STOP = threading.Event()
ACTIVE_TASK: dict[str, str | None] = {"id": None}
ACTIVE_TEST: dict[str, str | None] = {"id": None}
ACTIVE_LOCK = threading.Lock()


def _memory_service():
    if not settings.memory_enabled:
        return None
    try:
        memory = build_memory_service(recover_pending=True)
        return memory if memory.health() else None
    except Exception as exc:
        log.error("Persistent memory is unavailable (%s)", type(exc).__name__)
        return None


def _heartbeat(memory, *, sandbox_ready: bool) -> None:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        row = db.get(WorkerHeartbeat, WORKER_ID)
        status = "ready" if sandbox_ready and (not settings.memory_enabled or memory is not None) else "degraded"
        if row is None:
            row = WorkerHeartbeat(worker_id=WORKER_ID, status=status,
                                  sandbox_ready=sandbox_ready, memory_ready=memory is not None,
                                  last_seen=now)
            db.add(row)
        else:
            row.status = status
            row.sandbox_ready = sandbox_ready
            row.memory_ready = memory is not None
            row.last_seen = now
        with ACTIVE_LOCK:
            task_id = ACTIVE_TASK["id"]
            test_run_id = ACTIVE_TEST["id"]
        if task_id:
            task = db.get(Task, task_id)
            if task and task.status == "running":
                task.updated_at = now
        if test_run_id:
            test_run = db.get(TestRun, test_run_id)
            if test_run and test_run.status == "running":
                test_run.updated_at = now
        db.commit()


def _heartbeat_loop(memory, sandbox_ready: bool) -> None:
    while not STOP.is_set():
        try:
            _heartbeat(memory, sandbox_ready=sandbox_ready)
        except Exception as exc:
            log.exception("Worker heartbeat failed (%s)", type(exc).__name__)
        STOP.wait(5)


def _recover_stale_tasks() -> int:
    timeout = max(int(os.environ.get("AGENT_TIMEOUT", "600")) * 2, 60)
    threshold = datetime.now(timezone.utc) - timedelta(seconds=timeout)
    recovered = 0
    with SessionLocal() as db:
        stale = list(db.scalars(select(Task).where(Task.status == "running", Task.updated_at < threshold).with_for_update(skip_locked=True)))
        for task in stale:
            task.status = "queued"
            task.result = "Previous worker stopped before completing this task; it was returned to the queue."
            db.add(AgentEvent(task_id=task.id, kind="worker_recovered", message="Stale task requeued after worker restart.", payload={}))
            recovered += 1
        db.commit()
    return recovered


def _recover_stale_tests() -> int:
    timeout = max(int(os.environ.get("AGENT_TIMEOUT", "600")) * 2, 60)
    threshold = datetime.now(timezone.utc) - timedelta(seconds=timeout)
    recovered = 0
    with SessionLocal() as db:
        stale = list(db.scalars(select(TestRun).where(TestRun.status == "running", TestRun.updated_at < threshold)
                                .with_for_update(skip_locked=True)))
        for run in stale:
            run.status = "queued"
            run.output = "Previous worker stopped during this test run; it was returned to the queue."
            db.add(AgentEvent(task_id=run.task_id, kind="manual_test_recovered",
                              message="Stale test run requeued after worker restart.",
                              payload={"test_run_id": run.id}))
            recovered += 1
        db.commit()
    return recovered


def _claim_next() -> str | None:
    with SessionLocal() as db:
        task = db.scalar(select(Task).where(Task.status == "queued").order_by(Task.created_at).limit(1).with_for_update(skip_locked=True))
        if task is None:
            return None
        task.status = "running"
        db.add(AgentEvent(task_id=task.id, kind="worker_claimed", message="Background worker claimed this task.", payload={"worker_id": WORKER_ID}))
        db.commit()
        return task.id


def _claim_next_test() -> str | None:
    with SessionLocal() as db:
        run = db.scalar(select(TestRun).where(TestRun.status == "queued").order_by(TestRun.created_at)
                        .limit(1).with_for_update(skip_locked=True))
        if run is None:
            return None
        run.status = "running"
        db.add(AgentEvent(task_id=run.task_id, kind="manual_test_started",
                          message="Isolated worker started the queued project test run.",
                          payload={"test_run_id": run.id, "worker_id": WORKER_ID}))
        db.commit()
        return run.id


def _run_test_run(test_run_id: str) -> None:
    with SessionLocal() as db:
        test_run = db.get(TestRun, test_run_id)
        if not test_run or test_run.status != "running":
            return
        task = db.get(Task, test_run.task_id)
        project = db.get(Project, task.project_id) if task else None
        if not task or not project:
            test_run.status = "failed"
            test_run.output = "Associated task or project is missing."
            db.commit()
            return
        task_id, owner_id, project_id, project_root = task.id, project.owner_id, project.id, project.root_path

    project_path = Path(project_root)
    image, command = test_command(project_path)
    result = DockerSandbox().run(project_path, command, image=image)
    status = "passed" if result.passed else ("unavailable" if not result.available else "failed")
    output = redact_sensitive(result.output[-20_000:])
    with SessionLocal() as db:
        test_run = db.get(TestRun, test_run_id)
        if not test_run or test_run.status != "running":
            return
        test_run.status = status
        test_run.exit_code = result.exit_code
        test_run.output = output
        test_run.duration_seconds = int(result.duration_seconds)
        db.add(TestCase(test_run_id=test_run.id, name="manual project test suite", outcome=status,
                        details={"exit_code": result.exit_code, "duration_seconds": result.duration_seconds,
                                 "available": result.available}))
        db.add(AgentEvent(task_id=task_id, kind="manual_test_finished",
                          message=f"Manual test run {status}.", payload={"test_run_id": test_run.id, "status": status}))
        db.add(AuditLog(actor_id=owner_id, action="sandbox_tests_finished", entity_type="test_run",
                        entity_id=test_run.id, project_id=project_id, task_id=task_id,
                        details={"status": status, "duration_seconds": int(result.duration_seconds)}))
        db.commit()


def check_health() -> bool:
    try:
        with SessionLocal() as db:
            row = db.get(WorkerHeartbeat, WORKER_ID)
            return bool(row and row.status == "ready" and row.last_seen >= datetime.now(timezone.utc) - timedelta(seconds=30))
    except Exception:
        return False


def run_worker() -> None:
    memory = _memory_service()
    sandbox = DockerSandbox()
    sandbox_ready = sandbox.health() and sandbox.ensure_image()
    recovered = _recover_stale_tasks()
    recovered_tests = _recover_stale_tests()
    if recovered:
        log.warning("Requeued %d stale task(s) after worker restart", recovered)
    if recovered_tests:
        log.warning("Requeued %d stale test run(s) after worker restart", recovered_tests)
    heartbeat = threading.Thread(target=_heartbeat_loop, args=(memory, sandbox_ready), daemon=True, name="worker-heartbeat")
    heartbeat.start()

    def stop(_signum, _frame):
        STOP.set()

    signal.signal(signal.SIGTERM, stop)
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, stop)
    log.info("Background worker started", extra={"worker_id": WORKER_ID, "sandbox_ready": sandbox_ready, "memory_ready": memory is not None})
    last_recovery = time.monotonic()
    try:
        prefer_tests = True
        while not STOP.is_set():
            try:
                if time.monotonic() - last_recovery >= 30:
                    recovered = _recover_stale_tasks()
                    recovered_tests = _recover_stale_tests()
                    if recovered:
                        log.warning("Requeued %d stale task(s) during worker maintenance", recovered)
                    if recovered_tests:
                        log.warning("Requeued %d stale test run(s) during worker maintenance", recovered_tests)
                    last_recovery = time.monotonic()
                test_run_id = _claim_next_test() if prefer_tests else None
                if test_run_id:
                    with ACTIVE_LOCK:
                        ACTIVE_TEST["id"] = test_run_id
                    try:
                        _run_test_run(test_run_id)
                    finally:
                        with ACTIVE_LOCK:
                            ACTIVE_TEST["id"] = None
                    prefer_tests = False
                    continue
                task_id = _claim_next()
                if not task_id:
                    test_run_id = _claim_next_test()
                    if not test_run_id:
                        STOP.wait(1)
                        continue
                    with ACTIVE_LOCK:
                        ACTIVE_TEST["id"] = test_run_id
                    try:
                        _run_test_run(test_run_id)
                    finally:
                        with ACTIVE_LOCK:
                            ACTIVE_TEST["id"] = None
                    prefer_tests = False
                    continue
                with ACTIVE_LOCK:
                    ACTIVE_TASK["id"] = task_id
                try:
                    run_task(task_id, memory)
                finally:
                    with ACTIVE_LOCK:
                        ACTIVE_TASK["id"] = None
                prefer_tests = True
            except Exception as exc:
                log.exception("Worker loop failed (%s)", type(exc).__name__)
                STOP.wait(2)
    finally:
        STOP.set()
        heartbeat.join(timeout=8)
        try:
            _heartbeat(memory, sandbox_ready=sandbox_ready)
        except Exception:
            log.exception("Final worker heartbeat failed")
        engine.dispose()
        log.info("Background worker stopped", extra={"worker_id": WORKER_ID})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Exit nonzero if the worker heartbeat is not healthy")
    args = parser.parse_args()
    if args.check:
        raise SystemExit(0 if check_health() else 1)
    run_worker()
