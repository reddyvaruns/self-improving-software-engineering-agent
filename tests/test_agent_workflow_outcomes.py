from __future__ import annotations

import tempfile
import unittest
import json
from pathlib import Path

from app.agent.graph import build_graph
from app.agent.providers import ProviderUnavailable
from app.sandbox import SandboxResult


class Provider:
    name = "test-provider"

    def __init__(self, generated):
        self.generated = generated
        self.calls = []

    def complete(self, system, _prompt):
        self.calls.append(system)
        if system.startswith("Analyze"):
            return "Requirements analyzed."
        if "JSON array" in system:
            return '[{"step":"Implement"}]'
        if system.startswith("You are the testing specialist"):
            return json.dumps({"tests/test_candidate.py": "from pathlib import Path\n\ndef test_candidate_source_exists():\n    assert any(path.is_file() for path in Path('.').iterdir())\n"})
        if system.startswith("You are the independent code review specialist"):
            return '{"findings":[]}'
        if system.startswith("You are a careful"):
            if isinstance(self.generated, Exception):
                raise self.generated
            return self.generated
        raise AssertionError(system)


class Sandbox:
    def __init__(self, result=None):
        self.result = result or SandboxResult(True, True, 0, "passed", 0.01)
        self.runs = 0

    def run(self, root, _command, **_kwargs):
        self.runs += 1
        self.assert_files = sorted(p.name for p in root.iterdir())
        return self.result


class AgentWorkflowOutcomeTests(unittest.TestCase):
    def state(self, root):
        return {"task_id":"test-task", "title":"Test", "request":"Create a useful file",
                "project_root":str(root), "correction_round":0}

    def test_analysis_provider_failure_stops_before_planning_or_generation(self):
        class FailingProvider(Provider):
            def complete(self, system, prompt):
                if system.startswith("Analyze"):
                    raise ProviderUnavailable("Groq request failed with HTTP 401", status_code=401)
                return super().complete(system, prompt)

        provider = FailingProvider("{}")
        events = []
        with tempfile.TemporaryDirectory() as temporary:
            graph = build_graph(provider, Sandbox(), lambda *event: events.append(event))
            with self.assertRaises(ProviderUnavailable):
                graph.invoke(self.state(Path(temporary)))
        self.assertTrue(any(e[0] == "requirement_analysis_failed" for e in events))
        self.assertFalse(any(e[0] == "planning_started" for e in events))

    def test_explicit_no_changes_is_distinct_from_empty_or_malformed_output(self):
        provider = Provider('{"no_changes":true,"reason":"The requested behavior already exists."}')
        sandbox = Sandbox()
        with tempfile.TemporaryDirectory() as temporary:
            state = build_graph(provider, sandbox, lambda *_: None).invoke(self.state(Path(temporary)))
        self.assertTrue(state["no_changes"])
        self.assertEqual(state["final_status"], "completed")
        self.assertEqual(sandbox.runs, 0)
        self.assertEqual(state["stage_outcomes"]["review"]["status"], "skipped")

    def test_empty_generation_is_not_a_successful_no_change_and_gets_one_retry(self):
        provider = Provider("{}")
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(ProviderUnavailable):
                build_graph(provider, Sandbox(), lambda *_: None).invoke(self.state(Path(temporary)))
        self.assertEqual(provider.calls.count("You are a careful software engineer. Never include secrets. Make minimal changes and add tests."), 2)

    def test_valid_generated_files_are_tested_before_approval_state(self):
        provider = Provider('{"files":{"calculator.py":"def add(a, b): return a + b\\n"}}')
        sandbox = Sandbox()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "README.md").write_text("test project", encoding="utf-8")
            state = build_graph(provider, sandbox, lambda *_: None).invoke(self.state(root))
        self.assertEqual(state["candidate_files"]["calculator.py"], "def add(a, b): return a + b\n")
        self.assertIn("tests/test_candidate.py", state["candidate_files"])
        self.assertTrue(state["tests"]["passed"])
        self.assertEqual(state["final_status"], "awaiting_approval")
        self.assertEqual(sandbox.runs, 1)

    def test_unavailable_sandbox_does_not_create_approval_ready_state(self):
        provider = Provider('{"files":{"calculator.py":"def add(a, b): return a + b"}}')
        sandbox = Sandbox(SandboxResult(False, False, None, "Docker unavailable", 0))
        with tempfile.TemporaryDirectory() as temporary:
            state = build_graph(provider, sandbox, lambda *_: None).invoke(self.state(Path(temporary)))
        self.assertEqual(state["final_status"], "blocked")
        self.assertFalse(state["tests"]["passed"])


if __name__ == "__main__":
    unittest.main()
