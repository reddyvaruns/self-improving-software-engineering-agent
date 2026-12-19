from __future__ import annotations

import tempfile
import unittest
import json
from pathlib import Path

from app.agents.orchestrator_agent import EngineeringOrchestrator
from app.agents.orchestrator_agent.subagents.documentation_agent.agent import run as document
from app.agents.orchestrator_agent.subagents.code_review_agent.agent import run as review
from app.agents.orchestrator_agent.subagents.testing_agent.agent import run as run_testing_agent
from app.agent.providers import LocalPlanningFallback
from app.sandbox import SandboxResult


class Provider:
    name = "test-provider"

    def complete(self, system, _prompt):
        if system.startswith("Analyze"):
            return "Acceptance criteria recorded."
        if "JSON array" in system:
            return '[{"step":"Implement and verify"}]'
        if system.startswith("You are the testing specialist"):
            return json.dumps({"tests/test_candidate.py": "from app import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"})
        if system.startswith("You are the independent code review specialist"):
            return '{"findings":[]}'
        if system.startswith("You are a careful"):
            return '{"files":{"app.py":"print(1)\\n"}}'
        if system.startswith("You are the documentation"):
            return '{"docs/USAGE.md":"# Usage\\n"}'
        raise AssertionError(f"Unexpected specialist call: {system}")


class PassingSandbox:
    def __init__(self):
        self.files = []

    def run(self, *_args, **_kwargs):
        self.files = sorted(path.relative_to(_args[0]).as_posix() for path in _args[0].rglob("*"))
        return SandboxResult(True, True, 0, "passed", 0.01)


class SpecialistOrchestratorTests(unittest.TestCase):
    def test_orchestrator_invokes_all_seven_specialist_stages(self):
        events = []
        with tempfile.TemporaryDirectory() as temporary:
            graph = EngineeringOrchestrator(Provider(), PassingSandbox(),
                                            lambda *event: events.append(event)).build()
            state = graph.invoke({"task_id": "specialists", "title": "Task",
                                  "request": "Create a useful file", "project_root": temporary,
                                  "correction_round": 0})
        expected = {"requirement_analysis_started", "planning_started", "repository_analysis_started",
                    "code_generation_started", "sandbox_test_started", "code_review_started",
                    "documentation_review_started"}
        self.assertTrue(expected.issubset({event[0] for event in events}))
        self.assertEqual(state["final_status"], "awaiting_approval")
        self.assertEqual(state["documentation"]["status"], "not_required")

    def test_documentation_agent_generates_only_document_files_when_required(self):
        provider = Provider()
        result = document(provider, "Update the documentation for this feature", {"app.py": "print(1)"}, "")
        self.assertEqual(result["documentation"]["status"], "generated")
        self.assertEqual(result["documentation"]["candidate_files"], {"docs/USAGE.md": "# Usage\n"})

    def test_documentation_agent_rejects_source_changes(self):
        class UnsafeProvider(Provider):
            def complete(self, _system, _prompt):
                return '{"app.py":"unsafe"}'

        result = document(UnsafeProvider(), "Update documentation", {"app.py": "print(1)"}, "")
        self.assertEqual(result["documentation"]["status"], "missing")
        self.assertEqual(result["_stage_status"], "blocked")

    def test_review_does_not_allow_approval_without_passed_tests(self):
        result = review(Provider(), {"app.py": "print(1)"}, {"status": "unavailable", "passed": False},
                       "generated", False)
        self.assertFalse(result["needs_approval"])
        self.assertTrue(result["review_findings"])

    def test_review_high_severity_finding_blocks_owner_approval(self):
        class CriticalProvider(Provider):
            def complete(self, _system, _prompt):
                return json.dumps({"findings": [{"severity": "high", "issue": "Unsafe access check", "file": "app.py"}]})

        result = review(CriticalProvider(), {"app.py": "print(1)"}, {"status": "passed", "passed": True},
                       "generated", False)
        self.assertEqual(result["review_status"], "rejected")
        self.assertFalse(result["needs_approval"])

    def test_review_malformed_provider_output_fails_closed(self):
        class MalformedProvider(Provider):
            def complete(self, _system, _prompt):
                return "not json"

        result = review(MalformedProvider(), {"app.py": "print(1)"}, {"status": "passed", "passed": True},
                       "generated", False)
        self.assertEqual(result["review_status"], "blocked")
        self.assertFalse(result["needs_approval"])

    def test_testing_agent_generates_and_includes_tests_before_sandbox_run(self):
        sandbox = PassingSandbox()
        with tempfile.TemporaryDirectory() as temporary:
            result = run_testing_agent(temporary, "Add an add function", {"app.py": "def add(a, b): return a + b\n"},
                                       sandbox, Provider())
        self.assertEqual(result["tests"]["status"], "passed")
        self.assertIn("tests/test_candidate.py", result["candidate_files"])
        self.assertIn("tests/test_candidate.py", sandbox.files)

    def test_testing_agent_blocks_when_tests_are_missing_and_provider_is_offline(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = run_testing_agent(temporary, "Change behavior", {"app.py": "pass\n"},
                                       PassingSandbox(), LocalPlanningFallback())
        self.assertEqual(result["tests"]["status"], "blocked")
        self.assertFalse(result["tests"]["passed"])


if __name__ == "__main__":
    unittest.main()
