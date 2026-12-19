from __future__ import annotations

import unittest
from unittest.mock import patch

from app.agents.orchestrator_agent.subagents.code_review_agent.agent import run as run_review


class CodeReviewAgentTests(unittest.TestCase):
    def _passed_tests(self) -> dict:
        return {"status": "passed", "passed": True}

    def test_retries_once_on_malformed_json_and_includes_candidate_paths(self):
        class RetryReviewProvider:
            name = "groq"

            def __init__(self):
                self.calls = []

            def complete(self, _system: str, prompt: str) -> str:
                self.calls.append(prompt)
                if len(self.calls) == 1:
                    return "Looks good overall, no JSON."
                return '{"findings":[{"severity":"low","issue":"Add docstring","file":"app/schemas.py"}]}'

        provider = RetryReviewProvider()
        candidates = {"app/schemas.py": "x = 1\n", "tests/test_app.py": "assert True\n"}
        with patch("app.agents.orchestrator_agent.subagents.code_review_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_review(provider, candidates, self._passed_tests(), "generated", False)

        self.assertEqual(len(provider.calls), 2)
        self.assertIn("app/schemas.py", provider.calls[1])
        self.assertIn("tests/test_app.py", provider.calls[1])
        self.assertEqual(result["review_status"], "passed")
        self.assertTrue(result["needs_approval"])
        self.assertEqual(result["_stage_status"], "completed")

    def test_blocks_and_propagates_reason_when_retry_also_invalid(self):
        class AlwaysMalformedProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                return "not valid json"

        provider = AlwaysMalformedProvider()
        with patch("app.agents.orchestrator_agent.subagents.code_review_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_review(provider, {"app/schemas.py": "x = 1\n"}, self._passed_tests(), "generated", False)

        self.assertEqual(provider.calls, 2)
        self.assertEqual(result["review_status"], "blocked")
        self.assertFalse(result["needs_approval"])
        self.assertEqual(result["_stage_status"], "blocked")
        self.assertIn("JSONDecodeError", result["_stage_reason"])
        self.assertIn("JSONDecodeError", result["review"])

    def test_rejects_invalid_file_path_and_invalid_severity_with_reason(self):
        class BadPathThenBadSeverityProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                if self.calls == 1:
                    return '{"findings":[{"severity":"low","issue":"Check","file":"outside/other.py"}]}'
                return '{"findings":[{"severity":"urgent","issue":"Check","file":"app/schemas.py"}]}'

        provider = BadPathThenBadSeverityProvider()
        with patch("app.agents.orchestrator_agent.subagents.code_review_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_review(provider, {"app/schemas.py": "x = 1\n"}, self._passed_tests(), "generated", False)

        self.assertEqual(provider.calls, 2)
        self.assertEqual(result["review_status"], "blocked")
        self.assertFalse(result["needs_approval"])
        self.assertIn("ValueError: Review finding has an invalid severity or issue", result["_stage_reason"])
        self.assertIn("invalid severity or issue", result["review"])


if __name__ == "__main__":
    unittest.main()
