"""LangGraph execution graph with bounded self-correction and approval gating."""

from __future__ import annotations

import json
from typing import Any, Callable

from ...agents.orchestrator_agent.routing import after_test, resume_at
from ...agents.orchestrator_agent.state import AgentState
from ...agents.orchestrator_agent.subagents import (
    code_generation_agent, code_review_agent, documentation_agent, planning_agent,
    repository_analysis_agent, requirement_analysis_agent, testing_agent,
)
from ...agents.shared.output_validation import parse_generation, parse_json, safe_files
from ...sandbox import DockerSandbox
from ...redaction import redact_sensitive
from ...agent.providers import ChatProvider, ProviderUnavailable


Emit = Callable[[str, str, dict[str, Any]], None]


def _parse_json(text: str) -> Any:
    return parse_json(text)


def _safe_files(value: Any) -> dict[str, str]:
    return safe_files(value)


def _parse_generation(text: str) -> tuple[dict[str, str], bool, str]:
    return parse_generation(text)


def build_graph(provider: ChatProvider, sandbox: DockerSandbox, emit: Emit, *, max_corrections: int = 3,
                checkpoint: Callable[[dict[str, Any]], None] | None = None):
    """Build a real LangGraph; import failure is surfaced instead of a fake runner."""
    try:
        from langgraph.graph import END, StateGraph
    except ImportError as exc:
        raise RuntimeError("Install LangGraph to run agent sessions") from exc

    def node(graph_name: str, name: str, fn):
        def run(state: AgentState) -> AgentState:
            emit(name + "_started", f"Started: {name.replace('_', ' ')}", {"task_id": state["task_id"]})
            try:
                result = fn(state)
            except Exception as exc:
                message = str(exc)[:500] if isinstance(exc, ProviderUnavailable) else f"Stage failed ({type(exc).__name__})."
                outcomes = {**state.get("stage_outcomes", {}), graph_name: {
                    "status": "blocked" if isinstance(exc, ProviderUnavailable) else "failed",
                    "error_type": type(exc).__name__, "message": message,
                }}
                emit(name + "_failed", message, {"task_id": state["task_id"], "stage": graph_name,
                                                   "status": outcomes[graph_name]["status"],
                                                   "error_type": type(exc).__name__})
                failed_state = {**state, "stage_outcomes": outcomes, "_failure": {
                    "stage": graph_name, **outcomes[graph_name]}, "_resume_at": "__failed__"}
                if checkpoint is not None:
                    checkpoint(failed_state)
                raise
            next_state = {**state, **result}
            outcomes = dict(next_state.get("stage_outcomes", {}))
            stage_status = result.get("_stage_status", "completed")
            outcomes[graph_name] = {"status": stage_status}
            next_state["stage_outcomes"] = outcomes
            result.pop("_stage_status", None)
            emit(name + "_completed", f"Completed: {name.replace('_', ' ')}",
                 {"task_id": state["task_id"], "stage": graph_name, "status": stage_status})
            if graph_name == "test":
                next_state["_resume_at"] = after_test(next_state, max_corrections)
            else:
                next_state["_resume_at"] = {
                    "analyze": "plan", "plan": "inspect", "inspect": "generate",
                    "generate": "documentation", "documentation": "test",
                    "correct": "test", "review": "report",
                    "report": "__done__",
                }[graph_name]
            if checkpoint is not None:
                checkpoint(next_state)
            return {**result, "stage_outcomes": outcomes, "_resume_at": next_state["_resume_at"]}
        return run

    def analyze(state: AgentState) -> AgentState:
        return requirement_analysis_agent.run(provider, state["request"])

    def plan(state: AgentState) -> AgentState:
        return planning_agent.run(provider, state["request"], state.get("analysis", ""),
                                  state.get("provider_available", False))

    def inspect(state: AgentState) -> AgentState:
        return repository_analysis_agent.run(state["project_root"])

    def generate(state: AgentState) -> AgentState:
        return code_generation_agent.run(provider, state["request"], state.get("repository_summary", ""),
                                         state.get("provider_available", False))

    def test(state: AgentState) -> AgentState:
        return testing_agent.run(state["project_root"], state.get("request", ""),
                                 state.get("candidate_files", {}), sandbox, provider)

    def correct(state: AgentState) -> AgentState:
        round_number = state.get("correction_round", 0) + 1
        try:
            prompt = f"Fix the candidate files based on failed test output. Return ONLY a JSON object path to full file contents.\nTask: {state['request']}\nCandidate: {json.dumps(state.get('candidate_files', {}))[:18000]}\nTest output: {state.get('tests', {}).get('output', '')[:10000]}"
            files = _safe_files(_parse_json(provider.complete("Repair only the reported defect. Do not weaken tests.", prompt)))
            return {"candidate_files": {**state.get("candidate_files", {}), **files},
                    "correction_round": round_number}
        except (ProviderUnavailable, ValueError, TypeError):
            return {"correction_round": round_number}

    def review(state: AgentState) -> AgentState:
        return code_review_agent.run(provider, state.get("candidate_files", {}), state.get("tests", {}),
                                     state.get("generation_status", ""), state.get("no_changes", False),
                                     state.get("no_change_reason", ""))

    def document(state: AgentState) -> AgentState:
        if state.get("no_changes") or state.get("generation_status") == "blocked":
            return {"documentation": {"status": "not_required", "files": []}, "_stage_status": "skipped"}
        result = documentation_agent.run(provider, state["request"], state.get("candidate_files", {}),
                                         state.get("repository_summary", ""))
        documentation = dict(result.get("documentation", {}))
        docs = documentation.pop("candidate_files", {})
        candidates = {**state.get("candidate_files", {}), **docs}
        if docs:
            documentation["status"] = "updated"
        return {"candidate_files": candidates, "documentation": documentation,
                "_stage_status": result.get("_stage_status", "completed")}

    def report(state: AgentState) -> AgentState:
        tests = state.get("tests", {})
        if state.get("generation_status") == "blocked":
            note = "Task blocked: " + state.get("generation_error", "code generation was unavailable")
            status = "blocked"
        elif state.get("no_changes"):
            note, status = "Task completed with no changes: " + state.get("no_change_reason", ""), "completed"
        elif state.get("documentation", {}).get("status") == "missing":
            note, status = "Task blocked because the required documentation update could not be generated.", "blocked"
        elif tests.get("available") and not tests.get("passed"):
            note, status = "Task failed because candidate tests did not pass.", "failed"
        elif state.get("candidate_files") and not tests.get("available"):
            note, status = "Task blocked because candidate tests could not run.", "blocked"
        elif state.get("review_status") in {"blocked", "rejected"}:
            note, status = "Task blocked because independent code review did not clear the candidate.", "blocked"
        elif tests.get("passed"):
            note, status = "Candidate tests passed in the isolated Docker sandbox; human approval is required before application.", "awaiting_approval"
        else:
            note, status = "Task failed because generation produced no validated outcome.", "failed"
        docs_note = " Documentation status: " + state.get("documentation", {}).get("status", "not assessed") + "."
        return {"report": f"{note} {state.get('review', '')}{docs_note}", "final_status": status}

    graph = StateGraph(AgentState)
    graph.add_node("resume", lambda _state: {})
    graph.add_node("analyze", node("analyze", "requirement_analysis", analyze))
    graph.add_node("plan", node("plan", "planning", plan))
    graph.add_node("inspect", node("inspect", "repository_analysis", inspect))
    graph.add_node("generate", node("generate", "code_generation", generate))
    graph.add_node("test", node("test", "sandbox_test", test))
    graph.add_node("correct", node("correct", "self_correction", correct))
    graph.add_node("review", node("review", "code_review", review))
    graph.add_node("documentation", node("documentation", "documentation_review", document))
    graph.add_node("report", node("report", "final_report", report))
    graph.set_entry_point("resume")
    graph.add_conditional_edges("resume", resume_at, {
        "analyze": "analyze", "plan": "plan", "inspect": "inspect", "generate": "generate",
        "test": "test", "correct": "correct", "review": "review", "documentation": "documentation", "report": "report",
        "__done__": END,
    })
    graph.add_edge("analyze", "plan")
    graph.add_edge("plan", "inspect")
    graph.add_edge("inspect", "generate")
    graph.add_edge("generate", "documentation")
    graph.add_edge("documentation", "test")
    graph.add_conditional_edges("test", lambda state: after_test(state, max_corrections),
                                {"correct": "correct", "review": "review"})
    graph.add_edge("correct", "test")
    graph.add_edge("review", "report")
    graph.add_edge("report", END)
    return graph.compile()
