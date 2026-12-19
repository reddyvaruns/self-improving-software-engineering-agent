from __future__ import annotations

import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from app.agent.providers import GroqChatProvider, ProviderUnavailable


class Response:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


class GroqProviderTests(unittest.TestCase):
    def setUp(self):
        self.metrics = patch("app.agent.observability.record_model_call")
        self.metrics.start()
        self.addCleanup(self.metrics.stop)

    def error(self, status, body=b'{"error":"sensitive body"}'):
        return HTTPError("https://example.invalid", status, "error", {}, io.BytesIO(body))

    def test_preserves_user_agent_and_parses_completion(self):
        provider = GroqChatProvider("test-key", "test-model", max_retries=0)
        with patch("app.agent.providers.urlopen", return_value=Response({"choices":[{"finish_reason":"stop","message":{"content":"{}"}}]})) as call:
            self.assertEqual(provider.complete("system", "prompt"), "{}")
        request = call.call_args.args[0]
        self.assertEqual(request.get_header("User-agent"), "forge-engineering-agent/0.1")
        self.assertNotIn("test-key", request.full_url)

    def test_parses_provider_reported_usage_without_inventing_cost(self):
        provider = GroqChatProvider("test-key", "test-model", max_retries=0)
        payload = {"choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
                   "usage": {"prompt_tokens": 12, "completion_tokens": 7}}
        with patch("app.agent.providers.urlopen", return_value=Response(payload)):
            provider.complete("system", "prompt")
        self.assertEqual(provider.last_usage["total_tokens"], 19)
        self.assertIsNone(provider.last_usage["cost_usd"])

    def test_auth_error_is_not_retried_and_body_is_not_exposed(self):
        provider = GroqChatProvider("test-key", "test-model", max_retries=2, sleep=lambda _: None)
        with patch("app.agent.providers.urlopen", side_effect=self.error(401)) as call:
            with self.assertRaises(ProviderUnavailable) as raised:
                provider.complete("system", "prompt")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(raised.exception.status_code, 401)
        self.assertNotIn("sensitive body", str(raised.exception))

    def test_permanent_client_errors_are_not_retried(self):
        for status in (400, 401, 403):
            with self.subTest(status=status):
                provider = GroqChatProvider("test-key", "test-model", max_retries=2, sleep=lambda _: None)
                with patch("app.agent.providers.urlopen", side_effect=self.error(status)) as call:
                    with self.assertRaises(ProviderUnavailable):
                        provider.complete("system", "prompt")
                self.assertEqual(call.call_count, 1)

    def test_rate_limit_and_server_errors_retry_with_bounded_attempts(self):
        provider = GroqChatProvider("test-key", "test-model", max_retries=2, sleep=lambda _: None)
        with patch("app.agent.providers.urlopen", side_effect=[self.error(429), self.error(503), Response({"choices":[{"message":{"content":"ok"}}]})]) as call:
            self.assertEqual(provider.complete("system", "prompt"), "ok")
        self.assertEqual(call.call_count, 3)

    def test_empty_malformed_and_truncated_responses_fail(self):
        provider = GroqChatProvider("test-key", "test-model", max_retries=0)
        for payload in ({"choices":[]}, {"choices":[{"message":{"content":" "}}]},
                        {"choices":[{"finish_reason":"length","message":{"content":"{"}}]}):
            with self.subTest(payload=payload), patch("app.agent.providers.urlopen", return_value=Response(payload)):
                with self.assertRaises(ProviderUnavailable):
                    provider.complete("system", "prompt")
        class InvalidJson(Response):
            def read(self):
                return b"not-json"
        with patch("app.agent.providers.urlopen", return_value=InvalidJson({})):
            with self.assertRaisesRegex(ProviderUnavailable, "malformed completion"):
                provider.complete("system", "prompt")

    def test_truncated_response_records_usage_before_raising(self):
        provider = GroqChatProvider("test-key", "test-model", max_retries=0)
        payload = {
            "choices": [{"finish_reason": "length", "message": {"content": "partial"}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 200, "total_tokens": 250},
        }
        with patch("app.agent.observability.record_model_call") as record_mock, \
                patch("app.agent.providers.urlopen", return_value=Response(payload)):
            with self.assertRaisesRegex(ProviderUnavailable, "truncated"):
                provider.complete("system", "prompt")
        self.assertEqual(provider.last_usage["total_tokens"], 250)
        self.assertFalse(record_mock.call_args.args[3])
        self.assertEqual(record_mock.call_args.kwargs["usage"]["total_tokens"], 250)


if __name__ == "__main__":
    unittest.main()
