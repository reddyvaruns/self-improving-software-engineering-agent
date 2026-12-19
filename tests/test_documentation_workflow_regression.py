from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.agent.providers import LocalPlanningFallback, ProviderUnavailable
from app.agents.orchestrator_agent.subagents.documentation_agent.agent import run as run_doc
from app.sandbox import SandboxResult
from app.workflows.engineering_workflow.workflow import build_graph


class DocumentationWorkflowRegressionTests(unittest.TestCase):
    def _base_state(self, root: Path) -> dict:
        return {
            "task_id": "doc-reg-1",
            "title": "Test",
            "request": "Update validation and documentation",
            "project_root": str(root),
            "correction_round": 0,
        }

    # Test A: Invalid JSON after retries
    def test_a_invalid_json_after_retries_returns_incomplete(self):
        class InvalidJsonProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                return "not valid json"

        provider = InvalidJsonProvider()
        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(provider, "Update documentation", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(provider.calls, 2)
        self.assertEqual(result["documentation"]["status"], "incomplete")
        self.assertIn("JSONDecodeError", result["_stage_reason"])

    # Test B: Empty LLM response
    def test_b_empty_llm_response_retries_and_returns_incomplete(self):
        class EmptyProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                return ""

        provider = EmptyProvider()
        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(provider, "Update documentation", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(provider.calls, 2)
        self.assertEqual(result["documentation"]["status"], "incomplete")
        self.assertIn("empty response", result["_stage_reason"])

    # Test C: Documentation provider unavailable
    def test_c_provider_unavailable_returns_incomplete_and_workflow_continues(self):
        class DocUnavailableProvider:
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
                state = build_graph(DocUnavailableProvider(), PassingSandbox(), lambda *_: None).invoke(
                    self._base_state(Path(tmp))
                )
        self.assertEqual(state["documentation"]["status"], "incomplete")
        self.assertEqual(state["final_status"], "awaiting_approval")

    # Test D: Full workflow with documentation validation failure
    def test_d_full_workflow_with_doc_validation_failure_reaches_awaiting_approval(self):
        class DocInvalidJsonProvider:
            name = "groq"

            def complete(self, system: str, _prompt: str) -> str:
                if system.startswith("Analyze"):
                    return "Risks."
                if "JSON array" in system:
                    return '[{"step":"Implement"}]'
                if system.startswith("You are a careful"):
                    return json.dumps({"files": {"app/routes.py": "x = 1\n", "tests/test_app.py": "assert True\n"}})
                if system.startswith("You are the documentation"):
                    return ""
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
                state = build_graph(DocInvalidJsonProvider(), PassingSandbox(), lambda *_: None).invoke(
                    self._base_state(Path(tmp))
                )
        self.assertEqual(state["final_status"], "awaiting_approval")
        self.assertEqual(state["documentation"]["status"], "incomplete")
        self.assertIn("Documentation incomplete", state["report"])
        self.assertEqual(state["candidate_files"]["app/routes.py"], "x = 1\n")

    # Test E: Genuine missing documentation when no provider is configured
    def test_e_genuine_missing_documentation_without_provider_blocks(self):
        result = run_doc(LocalPlanningFallback(), "Update documentation", {"app/routes.py": "pass"}, "summary")
        self.assertEqual(result["documentation"]["status"], "missing")
        self.assertEqual(result["_stage_status"], "blocked")

    # Test F: Review and testing safeguards remain enforced even with incomplete documentation
    def test_f_incomplete_documentation_never_bypasses_tests_or_review(self):
        class DocEmptyProvider:
            name = "groq"

            def __init__(self, review_response: str):
                self.review_response = review_response

            def complete(self, system: str, _prompt: str) -> str:
                if system.startswith("Analyze"):
                    return "Risks."
                if "JSON array" in system:
                    return '[{"step":"Implement"}]'
                if system.startswith("You are a careful"):
                    return json.dumps({"files": {"app/routes.py": "x = 1\n", "tests/test_app.py": "assert True\n"}})
                if system.startswith("You are the documentation"):
                    return ""
                if system.startswith("You are the independent code review"):
                    return self.review_response
                if system.startswith("Repair only the reported defect"):
                    return json.dumps({"app/routes.py": "x = 1\n"})
                raise AssertionError(system)

        class FailingSandbox:
            def run(self, *_args, **_kwargs):
                return SandboxResult(True, False, 1, "failed", 0.1)

        class PassingSandbox:
            def run(self, *_args, **_kwargs):
                return SandboxResult(True, True, 0, "passed", 0.1)

        with tempfile.TemporaryDirectory() as tmp:
            with patch("app.agents.orchestrator_agent.subagents.requirement_analysis_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.planning_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.code_generation_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt", side_effect=lambda _k, d: d), \
                 patch("app.agents.orchestrator_agent.subagents.code_review_agent.agent.active_prompt", side_effect=lambda _k, d: d):
                failed_test_state = build_graph(DocEmptyProvider('{"findings":[]}'), FailingSandbox(), lambda *_: None).invoke(
                    self._base_state(Path(tmp))
                )
                rejected_review_state = build_graph(
                    DocEmptyProvider('{"findings":[{"severity":"high","issue":"Bug","file":"app/routes.py"}]}'),
                    PassingSandbox(),
                    lambda *_: None,
                ).invoke(self._base_state(Path(tmp)))

        self.assertEqual(failed_test_state["final_status"], "failed")
        self.assertEqual(rejected_review_state["final_status"], "blocked")


if __name__ == "__main__":
    unittest.main()
