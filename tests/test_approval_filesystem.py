from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.repository import apply_approved_files


class SimulatedProcessCrash(BaseException):
    pass


class ApprovalFilesystemTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="approval-files-")
        self.root = Path(self.temporary.name) / "project"
        self.backups = Path(self.temporary.name) / "versions"
        self.root.mkdir()
        (self.root / "a.py").write_text("old a\n", encoding="utf-8")
        (self.root / "b.py").write_text("old b\n", encoding="utf-8")

    def tearDown(self):
        self.temporary.cleanup()

    def test_repeat_approval_application_is_idempotent(self):
        files = {"a.py": "new a\n", "b.py": "new b\n"}
        first = apply_approved_files(self.root, files, self.backups, "task-1", snapshot_name="approval-1")
        second = apply_approved_files(self.root, files, self.backups, "task-1", snapshot_name="approval-1")
        self.assertEqual(first, second)
        self.assertEqual(len(list(self.backups.iterdir())), 1)
        self.assertEqual((self.root / "a.py").read_text(encoding="utf-8"), "new a\n")

    def test_retry_recovers_partial_filesystem_application_after_crash(self):
        files = {"a.py": "new a\n", "b.py": "new b\n"}
        real_replace = __import__("os").replace
        calls = 0

        def crash_during_second_file(source, target):
            nonlocal calls
            calls += 1
            if calls == 4:
                raise SimulatedProcessCrash()
            return real_replace(source, target)

        with patch("app.repository.os.replace", side_effect=crash_during_second_file):
            with self.assertRaises(SimulatedProcessCrash):
                apply_approved_files(self.root, files, self.backups, "task-1", snapshot_name="approval-2")

        self.assertEqual((self.root / "a.py").read_text(encoding="utf-8"), "new a\n")
        recovered = apply_approved_files(self.root, files, self.backups, "task-1", snapshot_name="approval-2")
        self.assertTrue((recovered / "manifest.json").is_file())
        self.assertEqual((self.root / "a.py").read_text(encoding="utf-8"), "new a\n")
        self.assertEqual((self.root / "b.py").read_text(encoding="utf-8"), "new b\n")
        self.assertFalse(any(self.root.glob(".agent-write-*.tmp")))

    def test_reusing_snapshot_identifier_for_different_changes_is_rejected(self):
        apply_approved_files(self.root, {"a.py": "approved\n"}, self.backups,
                             "task-1", snapshot_name="approval-3")
        with self.assertRaises(ValueError):
            apply_approved_files(self.root, {"a.py": "different\n"}, self.backups,
                                 "task-1", snapshot_name="approval-3")

    def test_recovery_does_not_overwrite_edits_made_after_interrupted_approval(self):
        files = {"a.py": "proposed\n"}
        snapshot = self.backups / "approval-4"
        apply_approved_files(self.root, files, self.backups, "task-1", snapshot_name="approval-4")
        # Model the crash window: durable journal exists but approval row was not committed;
        # an operator then changes the workspace before a retry.
        (self.root / "a.py").write_text("operator edit\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Project changed"):
            apply_approved_files(self.root, files, self.backups, "task-1", snapshot_name="approval-4")
        self.assertEqual((self.root / "a.py").read_text(encoding="utf-8"), "operator edit\n")


if __name__ == "__main__":
    unittest.main()
