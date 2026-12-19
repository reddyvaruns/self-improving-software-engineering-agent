from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    task_id: str
    title: str
    request: str
    project_root: str
    analysis: str
    plan: list[dict[str, str]]
    repository_summary: str
    candidate_files: dict[str, str]
    review: str
    review_status: str
    review_findings: list[str]
    tests: dict[str, Any]
    documentation: dict[str, Any]
    correction_round: int
    correction_status: str
    correction_error: str
    report: str
    needs_approval: bool
    approval_id: str | None
    provider_available: bool
    stage_outcomes: dict[str, dict[str, Any]]
    generation_status: str
    generation_error: str
    no_changes: bool
    no_change_reason: str
    final_status: str
    _failure: dict[str, Any]
    _resume_at: str
