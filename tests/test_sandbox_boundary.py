import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.sandbox import DockerSandbox
from app.repository import project_file


def _make_junction(link: Path, target: Path) -> bool:
    if os.name != "nt":
        return False
    command = f'mklink /J "{link}" "{target}"'
    result = subprocess.run(["cmd.exe", "/c", command], capture_output=True, text=True, check=False)
    return result.returncode == 0 and link.exists()


class SandboxBoundaryTests(unittest.TestCase):
    def test_unavailable_docker_never_falls_back_to_host_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            marker = root / "host_marker.txt"
            result = DockerSandbox(executable=None).run(root, f"touch {marker}")
            self.assertFalse(result.available)
            self.assertFalse(marker.exists())

    def test_snapshot_filter_excludes_dotenv_and_symlinks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "source"
            destination = Path(temporary) / "copy"
            root.mkdir()
            (root / "main.py").write_text("pass", encoding="utf-8")
            (root / ".env").write_text("SECRET=hidden", encoding="utf-8")
            outside = Path(temporary) / "outside.txt"
            outside.write_text("private", encoding="utf-8")
            outside_dir = Path(temporary) / "outside_dir"
            outside_dir.mkdir()
            (outside_dir / "secret.py").write_text("host secret", encoding="utf-8")
            try:
                (root / "linked.txt").symlink_to(outside)
                (root / "linked_dir").symlink_to(outside_dir, target_is_directory=True)
            except (OSError, NotImplementedError):
                _make_junction(root / "linked_dir", outside_dir)
            DockerSandbox._copy_safe_tree(root, destination)
            self.assertTrue((destination / "main.py").is_file())
            self.assertFalse((destination / ".env").exists())
            self.assertFalse((destination / "linked.txt").exists())
            self.assertFalse((destination / "linked_dir").exists())
            self.assertFalse((destination / "linked_dir" / "secret.py").exists())

    def test_copy_rejects_destination_nested_in_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "source"
            root.mkdir()
            with self.assertRaises(ValueError):
                DockerSandbox._copy_safe_tree(root, root / "copy")

    def test_copy_filters_windows_junctions_without_following_targets(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "source"
            destination = Path(temporary) / "copy"
            junction_target = root / "linked-dir"
            (junction_target / "nested").mkdir(parents=True)
            (junction_target / "nested" / "private.py").write_text("not copied", encoding="utf-8")
            original_is_junction = getattr(Path, "is_junction", lambda _self: False)

            def mark_fixture_as_junction(path):
                return path.name == "linked-dir" or original_is_junction(path)

            with patch.object(Path, "is_junction", mark_fixture_as_junction, create=True):
                DockerSandbox._copy_safe_tree(root, destination)
            self.assertFalse((destination / "linked-dir").exists())

    def test_project_paths_reject_traversal_and_symlink_escape(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary) / "project"
            base.mkdir()
            outside = Path(temporary) / "outside.txt"
            outside.write_text("outside", encoding="utf-8")
            for value in ("../outside.txt", r"..\outside.txt", "C:/outside.txt", "C:outside.txt"):
                with self.subTest(value=value), self.assertRaises(Exception):
                    project_file(base, value)
            try:
                (base / "escape.txt").symlink_to(outside)
            except (OSError, NotImplementedError):
                if not _make_junction(base / "escape_dir", outside.parent):
                    self.skipTest("Symlinks and junctions are not available on this host")
                with self.assertRaises(Exception):
                    project_file(base, "escape_dir/outside.txt")
            else:
                with self.assertRaises(Exception):
                    project_file(base, "escape.txt")


if __name__ == "__main__":
    unittest.main()
