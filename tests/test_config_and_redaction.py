import os
import unittest
from unittest.mock import patch

from app.config import Settings, load_dotenv
from app.cache import allow_login, clear_login_limit
import app.cache as cache
from app.redaction import contains_sensitive_value, redact_sensitive


class EnvironmentTests(unittest.TestCase):
    def test_process_environment_takes_precedence_and_compose_host_override_is_safe(self):
        values = {
            "APP_NAME": "test", "APP_ENV": "development", "APP_HOST": "127.0.0.1",
            "APP_PORT": "8000", "FRONTEND_PORT": "5173",
            "DATABASE_URL": "postgresql://agent:password%40value@localhost:5432/agentdb",
            "REDIS_URL": "redis://localhost:6379/0", "JWT_SECRET_KEY": "x" * 40,
            "APP_DATABASE_HOST": "postgres", "APP_REDIS_HOST": "redis",
            "DEBUG": "false", "SANDBOX_NETWORK_ENABLED": "false",
        }
        with patch.dict(os.environ, values, clear=True):
            settings = Settings.from_environment()
        self.assertEqual("postgresql://agent:password%40value@postgres:5432/agentdb", settings.database_url)
        self.assertEqual("redis://redis:6379/0", settings.redis_url)

    def test_dotenv_does_not_overwrite_existing_process_value(self):
        with patch.dict(os.environ, {"FORGE_TEST_SETTING": "process-value"}, clear=False):
            with __import__("tempfile").TemporaryDirectory() as temporary:
                path = __import__("pathlib").Path(temporary) / ".env"
                path.write_text("FORGE_TEST_SETTING=file-value\n", encoding="utf-8")
                load_dotenv(path)
            self.assertEqual("process-value", os.environ["FORGE_TEST_SETTING"])

    def test_local_login_rate_limit_has_bounded_attempt_count(self):
        identity = "unit-test-rate-limit@example.invalid"
        clear_login_limit(identity)
        self.assertTrue(allow_login(identity, maximum=2))
        self.assertTrue(allow_login(identity, maximum=2))
        self.assertFalse(allow_login(identity, maximum=2))
        clear_login_limit(identity)

    def test_redis_readiness_reconnects_with_application_url_after_startup_failure(self):
        from unittest.mock import Mock

        client = Mock()
        client.ping.return_value = True
        with patch.object(cache, "_redis", None), \
             patch("redis.Redis.from_url", return_value=client) as from_url:
            self.assertTrue(cache.redis_health())
            from_url.assert_called_once_with(
                cache.settings.redis_url,
                socket_connect_timeout=2,
                socket_timeout=2,
                decode_responses=True,
            )
            client.ping.assert_called_once_with()


class RedactionTests(unittest.TestCase):
    def test_common_secret_values_are_redacted(self):
        source = 'api_key="abcdef0123456789" Bearer abcdef0123456789abcdef0123456789'
        cleaned = redact_sensitive(source)
        self.assertNotIn("abcdef0123456789", cleaned)
        self.assertTrue(contains_sensitive_value(source))
        self.assertFalse(contains_sensitive_value("ordinary engineering requirements"))


if __name__ == "__main__":
    unittest.main()
