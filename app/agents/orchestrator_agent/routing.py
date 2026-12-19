from __future__ import annotations

from .state import AgentState


def resume_at(state: AgentState) -> str:
    node_name = state.get("_resume_at", "analyze")
    # Older saved checkpoints moved from generation directly into testing.
    if node_name == "test" and "documentation" not in state and state.get("candidate_files"):
        return "documentation"
    return node_name


def after_test(state: AgentState, max_corrections: int) -> str:
    tests = state.get("tests", {})
    if tests.get("available") and not tests.get("passed") and state.get("correction_round", 0) < max_corrections:
        return "correct"
    return "review"


def after_correct(state: AgentState) -> str:
    if state.get("correction_status") == "applied":
        return "test"
    return "review"
