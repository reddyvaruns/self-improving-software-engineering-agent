"""LangGraph execution graph with bounded self-correction and approval gating."""

from __future__ import annotations

import json
from typing import Any, Callable

from ...agents.orchestrator_agent.routing import after_correct, after_test, resume_at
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
            stage_reason = result.pop("_stage_reason", None)
            outcomes[graph_name] = {"status": stage_status, **({"reason": stage_reason} if stage_reason else {})}
            next_state["stage_outcomes"] = outcomes
            result.pop("_stage_status", None)
            completed_payload = {"task_id": state["task_id"], "stage": graph_name, "status": stage_status}
            if stage_reason:
                completed_payload["reason"] = stage_reason
            emit(name + "_completed", f"Completed: {name.replace('_', ' ')}", completed_payload)
            if graph_name == "test":
                next_state["_resume_at"] = after_test(next_state, max_corrections)
            elif graph_name == "correct":
                next_state["_resume_at"] = after_correct(next_state)
            else:
                next_state["_resume_at"] = {
                    "analyze": "plan", "plan": "inspect", "inspect": "generate",
                    "generate": "documentation", "documentation": "test",
                    "review": "report",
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
        previous_files = state.get("candidate_files", {})
        round_number = state.get("correction_round", 0) + 1
        try:
            prompt = f"Fix the candidate files based on failed test output. Return ONLY a JSON object path to full file contents.\nTask: {state['request']}\nCandidate: {json.dumps(previous_files)[:18000]}\nTest output: {state.get('tests', {}).get('output', '')[:10000]}"
            files = _safe_files(_parse_json(provider.complete("Repair only the reported defect. Do not weaken tests.", prompt)))
        except ProviderUnavailable as exc:
            reason = f"Self-correction skipped because the provider is unavailable ({str(exc)[:180]})."
            return {"correction_status": "provider_unavailable", "correction_error": str(exc)[:300],
                    "_stage_status": "blocked", "_stage_reason": reason}
        except (ValueError, TypeError) as exc:
            reason = f"Self-correction failed validation ({type(exc).__name__})."
            return {"correction_round": round_number, "correction_status": "invalid_output",
                    "correction_error": f"{type(exc).__name__}: {str(exc)[:200]}",
                    "_stage_status": "failed", "_stage_reason": reason}
        merged_files = {**previous_files, **files}
        if merged_files == previous_files:
            reason = "Self-correction produced no changes to candidate files; skipping redundant sandbox run."
            return {"correction_round": round_number, "correction_status": "unchanged",
                    "correction_error": reason, "_stage_status": "skipped", "_stage_reason": reason}
        return {"candidate_files": merged_files, "correction_round": round_number,
                "correction_status": "applied", "correction_error": "", "_stage_status": "completed"}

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
        payload = {"candidate_files": candidates, "documentation": documentation,
                   "_stage_status": result.get("_stage_status", "completed")}
        if "_stage_reason" in result:
            payload["_stage_reason"] = result["_stage_reason"]
        return payload

    def report(state: AgentState) -> AgentState:
        tests = state.get("tests", {})
        doc = state.get("documentation", {})
        doc_status = doc.get("status", "not assessed")
        doc_reason = str(doc.get("reason", ""))
        review_status = state.get("review_status", "")

        if state.get("generation_status") == "blocked":
            note = "Task blocked: " + state.get("generation_error", "code generation was unavailable")
            status = "blocked"
        elif state.get("no_changes"):
            note, status = "Task completed with no changes: " + state.get("no_change_reason", ""), "completed"
        elif doc_status == "missing":
            note = f"Task blocked because the required documentation update is missing ({doc_reason or 'no provider configured'})."
            status = "blocked"
        elif state.get("candidate_files") and not tests.get("available"):
            note, status = "Task blocked: Sandbox unavailable; candidate tests could not run.", "blocked"
        elif tests.get("available") and not tests.get("passed"):
            if tests.get("exit_code") is None:
                note, status = "Task failed: Sandbox execution failed.", "failed"
            else:
                note, status = "Task failed: Tests failed because of application code.", "failed"
        elif review_status in {"blocked", "rejected"}:
            note, status = "Task blocked because independent code review did not clear the candidate.", "blocked"
        elif tests.get("passed"):
            note = "Tests passed in the isolated Docker sandbox; human approval is required before application."
            status = "awaiting_approval"
        else:
            note, status = "Task failed because generation produced no validated outcome.", "failed"

        details: list[str] = []
        if state.get("correction_status") in {"provider_unavailable", "invalid_output", "unchanged"}:
            details.append(f"Self-correction {state['correction_status'].replace('_', ' ')}: {state.get('correction_error', '')}".strip())
        if review_status == "passed":
            details.append("Code review completed successfully.")
        elif state.get("review"):
            details.append(state["review"])
        if doc_status in {"updated", "generated"}:
            details.append("Documentation generated successfully.")
        elif doc_status == "incomplete":
            if "ProviderUnavailable" in doc_reason or "429" in doc_reason:
                details.append(f"Documentation incomplete due to provider unavailability ({doc_reason}).")
            else:
                details.append(f"Documentation incomplete ({doc_reason or 'validation failed'}).")
        details.append(f"Documentation status: {doc_status}.")
        return {"report": " ".join([note, *details]), "final_status": status}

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
    graph.add_conditional_edges("correct", after_correct, {"test": "test", "review": "review"})
    graph.add_edge("review", "report")
    graph.add_edge("report", END)
    return graph.compile()
