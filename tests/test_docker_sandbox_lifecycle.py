from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.sandbox import DockerSandbox


FAKE_DOCKER = r'''
import io, json, os, sys, tarfile, time
args = sys.argv[1:]
with open(os.environ["FAKE_DOCKER_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\n")
if args[0] == "info" or args[:2] == ["image", "inspect"]:
    raise SystemExit(0)
if args[0] == "exec":
    if "-i" in args:
        data = sys.stdin.buffer.read()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
            names = archive.getnames()
            assert "test_example.py" in names
            assert all(member.isfile() for member in archive.getmembers())
        raise SystemExit(0)
    mode = os.environ.get("FAKE_DOCKER_MODE", "success")
    if mode == "output":
        sys.stdout.write("X" * 2_000_000)
        sys.stdout.flush()
    elif mode == "sleep":
        time.sleep(20)
    elif mode == "failure":
        sys.stderr.write("test failed")
        raise SystemExit(7)
raise SystemExit(0)
'''


class DockerSandboxLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="sandbox-cli-test-")
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "test_example.py").write_text("assert True\n", encoding="utf-8")
        self.cli = self.root / "fake_docker.py"
        self.cli.write_text(FAKE_DOCKER, encoding="utf-8")
        self.log = self.root / "docker.jsonl"
        self.patch_env = patch.dict(os.environ, {"FAKE_DOCKER_LOG": str(self.log)})
        self.patch_env.start()
        self.sandbox = DockerSandbox(executable=[sys.executable, str(self.cli)],
                                     timeout_seconds=1, output_limit_bytes=1024)

    def tearDown(self):
        self.patch_env.stop()
        self.temporary.cleanup()

    def calls(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_caps_streamed_output_and_applies_container_resource_limits(self):
        with patch.dict(os.environ, {"FAKE_DOCKER_MODE": "output"}):
            result = self.sandbox.run(self.source, "python -m pytest")
        self.assertTrue(result.available)
        self.assertTrue(result.passed)
        self.assertLessEqual(len(result.output.encode("utf-8")), 1024)
        calls = self.calls()
        create = next(call for call in calls if call[0] == "create")
        for option in ("--network", "none", "--read-only", "--pids-limit", "128", "--memory",
                       "--memory-swap", "--cpus", "--cap-drop", "ALL", "--security-opt",
                       "no-new-privileges:true", "--user", "65534:65534"):
            self.assertIn(option, create)
        self.assertNotIn("--mount", create)
        self.assertIn("/workspace:rw,exec,nosuid,nodev,size=512m,uid=65534,gid=65534,mode=1777", create)
        transfer = next(call for call in calls if call[:3] == ["exec", "-i", next(arg for arg in create if arg.startswith("agent-run-"))])
        self.assertIn("python", transfer)
        self.assertFalse(any(call and call[0] == "cp" for call in calls))
        self.assertTrue(any(call[:3] == ["rm", "--force", next(arg for arg in create if arg.startswith("agent-run-"))]
                             for call in calls))

    def test_failed_command_still_removes_container(self):
        with patch.dict(os.environ, {"FAKE_DOCKER_MODE": "failure"}):
            result = self.sandbox.run(self.source, "python -m pytest")
        self.assertTrue(result.available)
        self.assertFalse(result.passed)
        self.assertEqual(result.exit_code, 7)
        self.assertTrue(any(call[:2] == ["rm", "--force"] for call in self.calls()))

    def test_timeout_kills_container_and_removes_it(self):
        with patch.dict(os.environ, {"FAKE_DOCKER_MODE": "sleep"}):
            result = self.sandbox.run(self.source, "python -m pytest")
        self.assertTrue(result.available)
        self.assertFalse(result.passed)
        self.assertIn("timed out", result.output)
        calls = self.calls()
        self.assertTrue(any(call[0] == "kill" for call in calls))
        self.assertTrue(any(call[:2] == ["rm", "--force"] for call in calls))

    def test_installs_requirements_txt_before_pytest_preserving_security_flags(self):
        (self.source / "requirements.txt").write_text("fastapi==0.115.0\n", encoding="utf-8")
        with patch.object(self.sandbox, "_prepare_python_wheels", return_value=(True, "")) as prep_mock:
            result = self.sandbox.run(self.source, "python -m pytest -p no:cacheprovider -q")
        self.assertTrue(result.available)
        self.assertTrue(result.passed)
        prep_mock.assert_called_once()
        calls = self.calls()
        create = next(call for call in calls if call[0] == "create")
        self.assertIn("--network", create)
        self.assertIn("none", create)
        self.assertIn("--read-only", create)
        exec_run = next(call for call in calls if call[:2] == ["exec", create[create.index("--name") + 1]])
        shell_cmd = exec_run[-1]
        self.assertIn("python -m pip install --no-index --find-links /workspace/.sandbox-wheels --target /workspace/.sandbox-deps -r /workspace/requirements.txt", shell_cmd)
        self.assertIn("PYTHONPATH=/workspace/.sandbox-deps", shell_cmd)
        self.assertTrue(shell_cmd.endswith("python -m pytest -p no:cacheprovider -q"))

    def test_dependency_preparation_failure_returns_clear_error(self):
        (self.source / "requirements.txt").write_text("nonexistent-pkg==0.0.0\n", encoding="utf-8")
        with patch.object(self.sandbox, "_prepare_python_wheels", return_value=(False, "No matching distribution")):
            result = self.sandbox.run(self.source, "python -m pytest")
        self.assertTrue(result.available)
        self.assertFalse(result.passed)
        self.assertIn("Sandbox dependency preparation failed", result.output)
        self.assertFalse(any(call[0] == "create" for call in self.calls()))

    def test_detects_nested_project_requirements_txt_and_ignores_ambiguous_subdirs(self):
        nested_source = self.root / "nested_repo"
        project_dir = nested_source / "patient-registration-api"
        (project_dir / "tests").mkdir(parents=True)
        (nested_source / "test_example.py").write_text("assert True\n", encoding="utf-8")
        (project_dir / "requirements.txt").write_text("fastapi==0.115.0\n", encoding="utf-8")
        (project_dir / "tests" / "test_example.py").write_text("assert True\n", encoding="utf-8")
        with patch.object(self.sandbox, "_prepare_python_wheels", return_value=(True, "")) as prep_mock:
            result = self.sandbox.run(nested_source, "python -m pytest -p no:cacheprovider -q")
        self.assertTrue(result.available)
        self.assertTrue(result.passed)
        prep_mock.assert_called_once()
        calls = self.calls()
        create = next(call for call in calls if call[0] == "create")
        exec_run = next(call for call in calls if call[:2] == ["exec", create[create.index("--name") + 1]])
        self.assertIn("-r /workspace/patient-registration-api/requirements.txt", exec_run[-1])

        # Multiple top-level dirs with requirements.txt should not guess
        other_dir = nested_source / "unrelated-service"
        other_dir.mkdir()
        (other_dir / "requirements.txt").write_text("flask==3.0.0\n", encoding="utf-8")
        self.assertIsNone(self.sandbox._find_requirements_file(nested_source))


if __name__ == "__main__":
    unittest.main()
