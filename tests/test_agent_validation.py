import unittest

from app.agent.graph import _safe_files
from app.agent.providers import LocalPlanningFallback


class AgentValidationTests(unittest.TestCase):
    def test_rejects_traversal_and_sensitive_paths(self):
        for path in ("../escape.py", r"..\escape.py", "C:/temp.py", "C:temp.py",
                     "//server/share.py", "nested//file.py", ".env", "nested/.env.local",
                     ".git/config", "id_rsa"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                _safe_files({path: "unsafe"})

    def test_rejects_non_string_or_oversized_changes(self):
        with self.assertRaises(ValueError):
            _safe_files({"app.py": 123})
        with self.assertRaises(ValueError):
            _safe_files({"app.py": "x" * 500_001})

    def test_local_fallback_plans_but_does_not_generate_code(self):
        fallback = LocalPlanningFallback()
        steps = fallback.complete("Return JSON array", "fix the bug")
        self.assertIn('"planned"', steps)
        self.assertIn("No code was generated", fallback.complete("generate", "fix the bug"))


if __name__ == "__main__":
    unittest.main()
