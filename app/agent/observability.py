"""Record provider call metadata without persisting prompts, completions, or keys."""

from __future__ import annotations

import logging

from ..db import SessionLocal
from ..models import ModelCall
from .context import current_task_id

log = logging.getLogger(__name__)


def record_model_call(provider: str, model: str, operation: str, succeeded: bool, duration_ms: int,
                      error_type: str = "", usage: dict | None = None) -> None:
    task_id = current_task_id.get()
    try:
        with SessionLocal() as db:
            db.add(ModelCall(task_id=task_id, provider=provider, model=model, operation=operation[:80],
                             succeeded=succeeded, duration_ms=max(0, duration_ms),
                             prompt_tokens=(usage or {}).get("prompt_tokens"),
                             completion_tokens=(usage or {}).get("completion_tokens"),
                             total_tokens=(usage or {}).get("total_tokens"),
                             cost_usd=(usage or {}).get("cost_usd"), error_type=error_type[:120]))
            db.commit()
    except Exception:
        log.exception("Could not persist model call metrics", extra={"task_id": task_id})
