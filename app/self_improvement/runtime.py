"""Versioned runtime prompt access for the isolated Forge agent workspace."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import AgentRuntimeState, AgentVersion


CONFIG_BOUNDS = {"workflow.max_corrections": (0, 10), "tool.sandbox_timeout_seconds": (1, 600)}


def active_prompt(agent_key: str, default: str, *, session: Session | None = None) -> str:
    """Return an approved active prompt override, falling back to source default."""
    if session is not None:
        state = session.get(AgentRuntimeState, "primary")
        version = session.get(AgentVersion, state.active_version_id) if state and state.active_version_id else None
        value = version.snapshot.get(agent_key) if version and isinstance(version.snapshot, dict) else None
        return value if isinstance(value, str) and value.strip() else default
    try:
        with SessionLocal() as db:
            return active_prompt(agent_key, default, session=db)
    except Exception:
        # An absent/unmigrated improvement schema must never prevent normal task execution.
        return default


def active_config(config_key: str, default: int, *, session: Session | None = None) -> int:
    """Resolve a bounded active workflow/tool setting without trusting snapshots blindly."""
    low_high = CONFIG_BOUNDS.get(config_key)
    if low_high is None:
        return default
    if session is not None:
        state = session.get(AgentRuntimeState, "primary")
        version = session.get(AgentVersion, state.active_version_id) if state and state.active_version_id else None
        value = version.snapshot.get(config_key) if version and isinstance(version.snapshot, dict) else None
        if isinstance(value, int) and not isinstance(value, bool) and low_high[0] <= value <= low_high[1]:
            return value
        return default
    try:
        with SessionLocal() as db:
            return active_config(config_key, default, session=db)
    except Exception:
        return default


def active_version(session: Session) -> AgentVersion | None:
    state = session.get(AgentRuntimeState, "primary")
    return session.get(AgentVersion, state.active_version_id) if state and state.active_version_id else None

