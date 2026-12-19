from __future__ import annotations

import unittest
from unittest.mock import patch

from app.agent.providers import LocalPlanningFallback, ProviderUnavailable
from app.agents.orchestrator_agent.subagents.requirement_analysis_agent import agent


class RequirementAnalysisAgentTests(unittest.TestCase):
    def test_local_fallback_blocks_generative_analysis(self):
        result = agent.run(LocalPlanningFallback(), "Build a feature")
        self.assertFalse(result["provider_available"])
        self.assertEqual(result["_stage_status"], "blocked")

    def test_retries_once_with_concise_instruction_on_truncation(self):
        class TruncatingThenSucceedingProvider:
            name = "groq"

            def __init__(self):
                self.calls = []

            def complete(self, system: str, prompt: str) -> str:
                self.calls.append((system, prompt))
                if len(self.calls) == 1:
                    raise ProviderUnavailable("Groq completion was truncated by the model token limit")
                return "- Risk: scope\n- Acceptance: tests pass"

        provider = TruncatingThenSucceedingProvider()
        long_request = "x" * 15_000
        with patch("app.agents.orchestrator_agent.subagents.requirement_analysis_agent.agent.active_prompt",
                   side_effect=lambda _key, default: default):
            result = agent.run(provider, long_request)

        self.assertTrue(result["provider_available"])
        self.assertIn("Acceptance", result["analysis"])
        self.assertEqual(len(provider.calls), 2)
        self.assertEqual(len(provider.calls[0][1]), 12_000)
        self.assertEqual(len(provider.calls[1][1]), 4_000)
        self.assertIn("ultra-concise", provider.calls[1][0])

    def test_non_truncation_provider_error_is_not_retried(self):
        class AuthFailingProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                raise ProviderUnavailable("Groq request failed with HTTP 401", status_code=401)

        provider = AuthFailingProvider()
        with patch("app.agents.orchestrator_agent.subagents.requirement_analysis_agent.agent.active_prompt",
                   side_effect=lambda _key, default: default):
            with self.assertRaises(ProviderUnavailable):
                agent.run(provider, "Analyze auth")
        self.assertEqual(provider.calls, 1)

    def test_repeated_truncation_raises_provider_unavailable(self):
        class AlwaysTruncatingProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                raise ProviderUnavailable("Groq completion was truncated by the model token limit")

        provider = AlwaysTruncatingProvider()
        with patch("app.agents.orchestrator_agent.subagents.requirement_analysis_agent.agent.active_prompt",
                   side_effect=lambda _key, default: default):
            with self.assertRaisesRegex(ProviderUnavailable, "truncated"):
                agent.run(provider, "Analyze large spec")
        self.assertEqual(provider.calls, 2)


if __name__ == "__main__":
    unittest.main()
