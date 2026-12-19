from __future__ import annotations

from typing import Any

from ...db import SessionLocal
from ...models import Task


class CheckpointManager:
    """Persist and restore graph snapshots using the existing Task checkpoint contract."""

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id

    def restore(self, task: Task) -> dict[str, Any]:
        return dict(task.checkpoint) if isinstance(task.checkpoint, dict) else {}

    def save(self, snapshot: dict[str, Any]) -> None:
        with SessionLocal() as db:
            task = db.get(Task, self.task_id)
            if task is None or task.status == "cancelled":
                raise RuntimeError("Task cancelled before checkpoint commit")
            task.checkpoint = snapshot
            task.checkpoint_node = snapshot.get("_resume_at")
            db.commit()
