from __future__ import annotations

import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from app.agent.graph import build_graph
from app.agent.providers import LocalPlanningFallback
from app.sandbox import SandboxResult


class UnusedSandbox:
    def run(self, *_args, **_kwargs):
        raise AssertionError("No candidate code should be executed by the local planner")


class CorrectionProvider:
    name = "test-provider"

    def complete(self, system, _prompt):
        if system.startswith("Analyze software"):
            return "Acceptance criteria: tests must pass."
        if "JSON array" in system:
            return '[{"step":"Implement and verify"}]'
        if system.startswith("You are the testing specialist"):
            return json.dumps({"tests/test_candidate.py": "from pathlib import Path\n\ndef test_candidate_source_exists():\n    assert any(path.is_file() for path in Path('.').iterdir())\n"})
        if system.startswith("You are the independent code review specialist"):
            return '{"findings":[]}'
        if system.startswith("You are a careful software engineer"):
            return '{"app.py":"first candidate"}'
        if system.startswith("Repair only"):
            return '{"app.py":"corrected candidate"}'
        raise AssertionError(f"Unexpected model operation: {system}")


class FailingThenPassingSandbox:
    def __init__(self):
        self.runs = 0
        self.candidate_contents = []

    def run(self, source, _command, *, image=None):
        self.runs += 1
        self.candidate_contents.append((source / "app.py").read_text(encoding="utf-8"))
        if self.runs == 1:
            return SandboxResult(True, False, 1, "assertion failed", 0.1)
        return SandboxResult(True, True, 0, "passed", 0.1)


class StopAfterCheckpoint(Exception):
    pass


@unittest.skipUnless(importlib.util.find_spec("langgraph"), "LangGraph is not installed")
class AgentCheckpointTests(unittest.TestCase):
    def test_graph_resumes_at_next_node_without_repeating_completed_analysis(self):
        with tempfile.TemporaryDirectory(prefix="agent-checkpoint-") as temporary:
            checkpointed = []
            first_events = []

            def stop_after_analysis(state):
                checkpointed.append(copy.deepcopy(state))
                if state["_resume_at"] == "plan":
                    raise StopAfterCheckpoint()

            graph = build_graph(LocalPlanningFallback(), UnusedSandbox(),
                                lambda *event: first_events.append(event), checkpoint=stop_after_analysis)
            initial = {"task_id": "task-1", "title": "Test", "request": "Inspect this repository",
                       "project_root": temporary, "correction_round": 0, "_resume_at": "analyze"}
            with self.assertRaises(StopAfterCheckpoint):
                graph.invoke(initial)

            resumed_events = []
            resumed_graph = build_graph(LocalPlanningFallback(), UnusedSandbox(),
                                        lambda *event: resumed_events.append(event))
            final_state = resumed_graph.invoke(checkpointed[-1])

        self.assertEqual(checkpointed[-1]["_resume_at"], "plan")
        self.assertFalse(any(event[0] == "requirement_analysis_started" for event in resumed_events))
        self.assertTrue(any(event[0] == "planning_started" for event in resumed_events))
        self.assertIn("Task blocked:", final_state["report"])

    def test_failed_sandbox_test_triggers_correction_and_regression_rerun(self):
        with tempfile.TemporaryDirectory(prefix="agent-correction-") as temporary:
            root = Path(temporary)
            (root / "app.py").write_text("original", encoding="utf-8")
            sandbox = FailingThenPassingSandbox()
            graph = build_graph(CorrectionProvider(), sandbox, lambda *_event: None, max_corrections=3)
            result = graph.invoke({"task_id": "task-2", "title": "Fix", "request": "Correct app",
                                   "project_root": str(root), "correction_round": 0})

        self.assertEqual(sandbox.runs, 2)
        self.assertEqual(sandbox.candidate_contents, ["first candidate", "corrected candidate"])
        self.assertEqual(result["correction_round"], 1)
        self.assertTrue(result["tests"]["passed"])
        self.assertTrue(result["needs_approval"])


if __name__ == "__main__":
    unittest.main()
