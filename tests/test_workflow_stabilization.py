from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.agent.providers import ProviderUnavailable
from app.sandbox import SandboxResult
from app.workflows.engineering_workflow.workflow import build_graph


class WorkflowStabilizationTests(unittest.TestCase):
    def _base_state(self, root: Path) -> dict:
        return {
            "task_id": "t-stab",
            "title": "Test",
            "request": "Improve validation",
            "project_root": str(root),
            "correction_round": 0,
        }

    def test_self_correction_does_not_rerun_tests_when_provider_unavailable_or_unchanged(self):
        class RateLimitedCorrectionProvider:
            name = "groq"

            def complete(self, system: str, _prompt: str) -> str:
                if system.startswith("Analyze"):
                    return "Risks and criteria."
                if "JSON array" in system:
                    return '[{"step":"Implement"}]'
                if system.startswith("You are a careful"):
                    return json.dumps({"files": {"app.py": "x = 1\n", "tests/test_app.py": "assert True\n"}})
                if system.startswith("Repair only the reported defect"):
                    raise ProviderUnavailable("Groq rate limit exceeded (HTTP 429)", status_code=429, retryable=True)
                raise AssertionError(system)

        class FailingSandbox:
            def __init__(self):
                self.runs = 0

            def run(self, *_args, **_kwargs):
                self.runs += 1
                return SandboxResult(True, False, 1, "AssertionError", 0.1)

        sandbox = FailingSandbox()
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.agents.orchestrator_agent.subagents.requirement_analysis_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.planning_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.code_generation_agent.agent.active_prompt", side_effect=lambda _k, d: d):
                state = build_graph(RateLimitedCorrectionProvider(), sandbox, lambda *_: None, max_corrections=3).invoke(
                    self._base_state(Path(tmp))
                )
        self.assertEqual(sandbox.runs, 1)
        self.assertEqual(state["correction_round"], 0)
        self.assertEqual(state["correction_status"], "provider_unavailable")
        self.assertEqual(state["final_status"], "failed")
        self.assertIn("Tests failed because of application code", state["report"])
        self.assertIn("Self-correction provider unavailable", state["report"])

    def test_self_correction_skips_redundant_test_when_files_unchanged(self):
        class UnchangedCorrectionProvider:
            name = "groq"

            def complete(self, system: str, _prompt: str) -> str:
                if system.startswith("Analyze"):
                    return "Risks and criteria."
                if "JSON array" in system:
                    return '[{"step":"Implement"}]'
                if system.startswith("You are a careful"):
                    return json.dumps({"files": {"app.py": "x = 1\n", "tests/test_app.py": "assert True\n"}})
                if system.startswith("Repair only the reported defect"):
                    return json.dumps({"app.py": "x = 1\n"})
                raise AssertionError(system)

        class FailingSandbox:
            def __init__(self):
                self.runs = 0

            def run(self, *_args, **_kwargs):
                self.runs += 1
                return SandboxResult(True, False, 1, "AssertionError", 0.1)

        sandbox = FailingSandbox()
        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.agents.orchestrator_agent.subagents.requirement_analysis_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.planning_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.code_generation_agent.agent.active_prompt", side_effect=lambda _k, d: d):
                state = build_graph(UnchangedCorrectionProvider(), sandbox, lambda *_: None, max_corrections=3).invoke(
                    self._base_state(Path(tmp))
                )
        self.assertEqual(sandbox.runs, 1)
        self.assertEqual(state["correction_status"], "unchanged")
        self.assertIn("Self-correction unchanged", state["report"])

    def test_final_report_distinguishes_doc_429_vs_validation_and_success(self):
        class Doc429Provider:
            name = "groq"

            def complete(self, system: str, _prompt: str) -> str:
                if system.startswith("Analyze"):
                    return "Risks."
                if "JSON array" in system:
                    return '[{"step":"Implement"}]'
                if system.startswith("You are a careful"):
                    return json.dumps({"files": {"app/routes.py": "x = 1\n", "tests/test_app.py": "assert True\n"}})
                if system.startswith("You are the documentation"):
                    raise ProviderUnavailable("Groq rate limit exceeded (HTTP 429)", status_code=429, retryable=True)
                if system.startswith("You are the independent code review"):
                    return '{"findings":[]}'
                raise AssertionError(system)

        class PassingSandbox:
            def run(self, *_args, **_kwargs):
                return SandboxResult(True, True, 0, "passed", 0.1)

        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.agents.orchestrator_agent.subagents.requirement_analysis_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.planning_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.code_generation_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.code_review_agent.agent.active_prompt", side_effect=lambda _k, d: d):
                state = build_graph(Doc429Provider(), PassingSandbox(), lambda *_: None).invoke(self._base_state(Path(tmp)))
        self.assertEqual(state["final_status"], "awaiting_approval")
        self.assertEqual(state["documentation"]["status"], "incomplete")
        self.assertIn("provider unavailability", state["report"])
        self.assertIn("HTTP 429", state["report"])
        self.assertIn("Code review completed successfully.", state["report"])


if __name__ == "__main__":
    unittest.main()
