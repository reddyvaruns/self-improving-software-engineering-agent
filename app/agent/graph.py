"""LangGraph execution graph with bounded self-correction and approval gating."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, TypedDict

from ..sandbox import DockerSandbox
from ..path_safety import is_link_or_junction, is_sensitive_path, validate_relative_path
from ..redaction import contains_sensitive_value, redact_sensitive
from ..testing import test_command
from .providers import ChatProvider, LocalPlanningFallback, ProviderUnavailable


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
    tests: dict[str, Any]
    correction_round: int
    report: str
    needs_approval: bool
    approval_id: str | None
    provider_available: bool
    _resume_at: str


Emit = Callable[[str, str, dict[str, Any]], None]


def _parse_json(text: str) -> Any:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1)
    return json.loads(text)


def _safe_files(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise ValueError("Generated changes must be a JSON object mapping paths to file contents")
    if len(value) > 30 or sum(len(v) for v in value.values()) > 500_000:
        raise ValueError("Generated change set exceeds configured limits")
    safe: dict[str, str] = {}
    for name, content in value.items():
        try:
            parts = validate_relative_path(name)
        except ValueError:
            raise ValueError(f"Generated path is not allowed: {name}") from None
        if is_sensitive_path(parts) or any(part in {".git", "node_modules", "venv", ".venv"} for part in parts):
            raise ValueError(f"Generated path is not allowed: {name}")
        if contains_sensitive_value(content):
            raise ValueError("Generated file contains a credential-like value and was discarded")
        safe["/".join(parts)] = content
    return safe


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
            result = fn(state)
            emit(name + "_completed", f"Completed: {name.replace('_', ' ')}", {"task_id": state["task_id"]})
            next_state = {**state, **result}
            if graph_name == "test":
                tests = next_state.get("tests", {})
                next_state["_resume_at"] = (
                    "correct" if tests.get("available") and not tests.get("passed")
                    and next_state.get("correction_round", 0) < max_corrections else "review"
                )
            else:
                next_state["_resume_at"] = {
                    "analyze": "plan", "plan": "inspect", "inspect": "generate",
                    "generate": "test", "correct": "test", "review": "report",
                    "report": "__done__",
                }[graph_name]
            if checkpoint is not None:
                checkpoint(next_state)
            return {**result, "_resume_at": next_state["_resume_at"]}
        return run

    def analyze(state: AgentState) -> AgentState:
        try:
            value = provider.complete("Analyze software engineering requirements. Return concise risks and acceptance criteria.", redact_sensitive(state["request"]))
        except ProviderUnavailable as exc:
            value = f"Provider unavailable; analysis is limited: {exc}"
        return {"analysis": value, "provider_available": not value.startswith("Provider unavailable;")}

    def plan(state: AgentState) -> AgentState:
        try:
            if not state.get("provider_available", False):
                raise ProviderUnavailable("Using local planning fallback")
            raw = provider.complete("Return a JSON array of concise implementation steps. Do not include markdown.", redact_sensitive(state["request"] + "\n\nAnalysis:\n" + state.get("analysis", "")))
            parsed = _parse_json(raw)
            steps = parsed if isinstance(parsed, list) else []
        except (ProviderUnavailable, ValueError, TypeError):
            steps = LocalPlanningFallback().complete("JSON array", state["request"])
            steps = _parse_json(steps)
        return {"plan": [{"step": str(x.get("step", x))[:500], "status": "planned"} for x in steps[:20]]}

    def inspect(state: AgentState) -> AgentState:
        root = Path(state["project_root"]).resolve(strict=True)
        files: list[str] = []
        snippets: list[str] = []
        for path in sorted(root.rglob("*")):
            relative_parts = path.relative_to(root).parts
            linked_parent = any(is_link_or_junction(root.joinpath(*relative_parts[:index]))
                                for index in range(1, len(relative_parts)))
            if not path.is_file() or is_link_or_junction(path) or linked_parent or any(x in {".git", ".venv", "venv", "node_modules", "__pycache__", ".env", ".env.local", ".env.production"} for x in relative_parts):
                continue
            relative = path.relative_to(root).as_posix()
            files.append(relative)
            if len(snippets) < 20 and path.stat().st_size <= 12_000 and path.suffix.lower() in {".py", ".ts", ".tsx", ".js", ".json", ".md"}:
                try:
                    snippets.append(f"\n--- {relative} ---\n" + redact_sensitive(path.read_text(encoding="utf-8")[:2_000]))
                except (UnicodeError, OSError):
                    pass
            if len(files) >= 300:
                break
        return {"repository_summary": "Files:\n" + "\n".join(files[:300]) + "\n\nSelected source:\n" + "\n".join(snippets)}

    def generate(state: AgentState) -> AgentState:
        if isinstance(provider, LocalPlanningFallback) or not state.get("provider_available", False):
            return {"candidate_files": {}, "review": "No provider configured; no code generated."}
        prompt = "Return ONLY JSON object mapping safe relative file paths to complete file contents. No markdown. Task: " + redact_sensitive(state["request"]) + "\nRepository:\n" + redact_sensitive(state.get("repository_summary", "")[:20_000])
        try:
            raw = provider.complete("You are a careful software engineer. Never include secrets. Make minimal changes and add tests.", prompt)
            files = _safe_files(_parse_json(raw))
            return {"candidate_files": files, "review": "Generated changes require sandbox tests and human approval before application."}
        except (ProviderUnavailable, ValueError, TypeError) as exc:
            return {"candidate_files": {}, "review": f"Code generation unavailable or invalid: {type(exc).__name__}."}

    def test(state: AgentState) -> AgentState:
        candidate = state.get("candidate_files", {})
        if not candidate:
            return {"tests": {"available": False, "passed": False, "output": "No candidate code to test."}}
        sandbox_root = Path(state["project_root"]).resolve(strict=True)
        # Sandbox receives a temporary clone with candidate files, never the live project.
        import tempfile
        with tempfile.TemporaryDirectory(prefix="agent-candidate-") as temp:
            clone = Path(temp) / "repo"
            DockerSandbox._copy_safe_tree(sandbox_root, clone)
            for name, content in candidate.items():
                target = (clone / name).resolve()
                if clone.resolve() not in target.parents:
                    raise ValueError("Candidate path escaped isolated workspace")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            image, command = test_command(clone)
            result = sandbox.run(clone, command, image=image)
        data = {"available": result.available, "passed": result.passed, "exit_code": result.exit_code, "output": redact_sensitive(result.output[-12_000:]), "duration_seconds": result.duration_seconds}
        return {"tests": data}

    def correct(state: AgentState) -> AgentState:
        round_number = state.get("correction_round", 0) + 1
        try:
            prompt = f"Fix the candidate files based on failed test output. Return ONLY a JSON object path to full file contents.\nTask: {state['request']}\nCandidate: {json.dumps(state.get('candidate_files', {}))[:18000]}\nTest output: {state.get('tests', {}).get('output', '')[:10000]}"
            files = _safe_files(_parse_json(provider.complete("Repair only the reported defect. Do not weaken tests.", prompt)))
            return {"candidate_files": files, "correction_round": round_number}
        except (ProviderUnavailable, ValueError, TypeError):
            return {"correction_round": round_number}

    def review(state: AgentState) -> AgentState:
        count = len(state.get("candidate_files", {}))
        summary = f"Reviewed {count} proposed file change(s). All changes require explicit human approval; files have not been applied."
        return {"review": summary, "needs_approval": count > 0}

    def report(state: AgentState) -> AgentState:
        tests = state.get("tests", {})
        note = "Tests passed in the isolated Docker sandbox." if tests.get("passed") else ("Sandbox unavailable or tests failed; review the captured result." if tests else "No code tests were run.")
        return {"report": f"Task analysis complete. {note} {state.get('review', '')}"}

    graph = StateGraph(AgentState)
    graph.add_node("resume", lambda _state: {})
    graph.add_node("analyze", node("analyze", "requirement_analysis", analyze))
    graph.add_node("plan", node("plan", "planning", plan))
    graph.add_node("inspect", node("inspect", "repository_analysis", inspect))
    graph.add_node("generate", node("generate", "code_generation", generate))
    graph.add_node("test", node("test", "sandbox_test", test))
    graph.add_node("correct", node("correct", "self_correction", correct))
    graph.add_node("review", node("review", "code_review", review))
    graph.add_node("report", node("report", "final_report", report))
    graph.set_entry_point("resume")
    graph.add_conditional_edges("resume", lambda state: state.get("_resume_at", "analyze"), {
        "analyze": "analyze", "plan": "plan", "inspect": "inspect", "generate": "generate",
        "test": "test", "correct": "correct", "review": "review", "report": "report",
        "__done__": END,
    })
    graph.add_edge("analyze", "plan")
    graph.add_edge("plan", "inspect")
    graph.add_edge("inspect", "generate")
    graph.add_edge("generate", "test")
    graph.add_conditional_edges("test", lambda s: "correct" if (s.get("tests", {}).get("available") and not s.get("tests", {}).get("passed") and s.get("correction_round", 0) < max_corrections) else "review", {"correct": "correct", "review": "review"})
    graph.add_edge("correct", "test")
    graph.add_edge("review", "report")
    graph.add_edge("report", END)
    return graph.compile()
