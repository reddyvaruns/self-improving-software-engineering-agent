"""Record provider call metadata without persisting prompts, completions, or keys."""

from __future__ import annotations

import logging

from ..db import SessionLocal
from ..models import ModelCall
from .context import current_task_id

log = logging.getLogger(__name__)


def record_model_call(provider: str, model: str, operation: str, succeeded: bool, duration_ms: int, error_type: str = "") -> None:
    task_id = current_task_id.get()
    try:
        with SessionLocal() as db:
            db.add(ModelCall(task_id=task_id, provider=provider, model=model, operation=operation[:80],
                             succeeded=succeeded, duration_ms=max(0, duration_ms), error_type=error_type[:120]))
            db.commit()
    except Exception:
        log.exception("Could not persist model call metrics", extra={"task_id": task_id})
