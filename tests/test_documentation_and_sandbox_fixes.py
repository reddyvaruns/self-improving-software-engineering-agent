from __future__ import annotations

import subprocess
import unittest
from unittest.mock import patch

from app.agents.orchestrator_agent.subagents.documentation_agent.agent import run as run_doc
from app.sandbox import DockerSandbox


class DocumentationRetryAndReasonTests(unittest.TestCase):
    def test_retries_once_on_invalid_json_and_succeeds(self):
        class RetryDocProvider:
            name = "groq"

            def __init__(self):
                self.calls = []

            def complete(self, _system: str, prompt: str) -> str:
                self.calls.append(prompt)
                if len(self.calls) == 1:
                    return "Here is the documentation update without JSON."
                return '{"README.md": "# Updated docs\\n"}'

        provider = RetryDocProvider()
        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(provider, "Update documentation for API", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(len(provider.calls), 2)
        self.assertIn("did not match the required JSON schema", provider.calls[1])
        self.assertEqual(result["_stage_status"], "completed")
        self.assertEqual(result["documentation"]["status"], "generated")
        self.assertEqual(result["documentation"]["files"], ["README.md"])

    def test_records_validation_reason_when_retry_also_fails(self):
        class AlwaysInvalidProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                return '{"app/main.py": "not documentation"}'

        provider = AlwaysInvalidProvider()
        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(provider, "Update documentation", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(provider.calls, 2)
        self.assertEqual(result["_stage_status"], "blocked")
        self.assertEqual(result["documentation"]["status"], "incomplete")
        self.assertIn("ValueError", result["_stage_reason"])

    def test_reports_provider_429_failure_reason(self):
        class RateLimitedProvider:
            name = "groq"

            def complete(self, _system: str, _prompt: str) -> str:
                raise ProviderUnavailable("Groq rate limit exceeded (HTTP 429)", status_code=429, retryable=True)

        from app.agent.providers import ProviderUnavailable
        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(RateLimitedProvider(), "Update documentation", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(result["_stage_status"], "blocked")
        self.assertEqual(result["documentation"]["status"], "incomplete")
        self.assertIn("HTTP 429", result["_stage_reason"])

    def test_empty_response_retries_and_reports_clear_failure_if_still_empty(self):
        class AlwaysEmptyProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                return "   "

        provider = AlwaysEmptyProvider()
        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(provider, "Update documentation", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(provider.calls, 2)
        self.assertEqual(result["_stage_status"], "blocked")
        self.assertEqual(result["documentation"]["status"], "incomplete")
        self.assertIn("empty response", result["_stage_reason"])

    def test_empty_then_valid_json_succeeds_on_retry(self):
        class EmptyThenValidProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                if self.calls == 1:
                    return ""
                return '{"docs/API.md": "# API\\n"}'

        provider = EmptyThenValidProvider()
        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(provider, "Update documentation", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(provider.calls, 2)
        self.assertEqual(result["_stage_status"], "completed")
        self.assertEqual(result["documentation"]["status"], "generated")
        self.assertEqual(result["documentation"]["files"], ["docs/API.md"])
        self.assertEqual(result["documentation"]["reason"], result["_stage_reason"])

    def test_preserves_safe_files_path_traversal_rejection(self):
        class TraversalProvider:
            name = "groq"

            def complete(self, _system: str, _prompt: str) -> str:
                return '{"../README.md": "# Escape"}'

        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(TraversalProvider(), "Update documentation", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(result["_stage_status"], "blocked")
        self.assertEqual(result["documentation"]["status"], "incomplete")
        self.assertIn("ValueError", result["_stage_reason"])

    def test_reports_provider_429_failure_reason(self):
        class RateLimitedProvider:
            name = "groq"

            def complete(self, _system: str, _prompt: str) -> str:
                raise ProviderUnavailable("Groq rate limit exceeded (HTTP 429)", status_code=429, retryable=True)

        from app.agent.providers import ProviderUnavailable
        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(RateLimitedProvider(), "Update documentation", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(result["_stage_status"], "blocked")
        self.assertEqual(result["documentation"]["status"], "incomplete")
        self.assertIn("HTTP 429", result["_stage_reason"])

    def test_empty_response_retries_and_reports_clear_failure_if_still_empty(self):
        class AlwaysEmptyProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                return "   "

        provider = AlwaysEmptyProvider()
        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(provider, "Update documentation", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(provider.calls, 2)
        self.assertEqual(result["_stage_status"], "blocked")
        self.assertEqual(result["documentation"]["status"], "incomplete")
        self.assertIn("empty response", result["_stage_reason"])

    def test_empty_then_valid_json_succeeds_on_retry(self):
        class EmptyThenValidProvider:
            name = "groq"

            def __init__(self):
                self.calls = 0

            def complete(self, _system: str, _prompt: str) -> str:
                self.calls += 1
                if self.calls == 1:
                    return ""
                return '{"docs/API.md": "# API\\n"}'

        provider = EmptyThenValidProvider()
        with patch("app.agents.orchestrator_agent.subagents.documentation_agent.agent.active_prompt",
                   side_effect=lambda _k, d: d):
            result = run_doc(provider, "Update documentation", {"app/routes.py": "pass"}, "summary")

        self.assertEqual(provider.calls, 2)
        self.assertEqual(result["_stage_status"], "completed")
        self.assertEqual(result["documentation"]["status"], "generated")
        self.assertEqual(result["documentation"]["files"], ["docs/API.md"])


class DockerSandboxHealthTimeoutTests(unittest.TestCase):
    def test_health_uses_10_second_timeout(self):
        sandbox = DockerSandbox(executable="docker")
        with patch("app.sandbox.subprocess.run", return_value=subprocess.CompletedProcess(["docker"], 0, "29.10.2\n", "")) as run_mock:
            self.assertTrue(sandbox.health())
        self.assertEqual(run_mock.call_args.kwargs["timeout"], 10)


if __name__ == "__main__":
    unittest.main()
