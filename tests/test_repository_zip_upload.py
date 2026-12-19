"""Unit and HTTP integration tests for safe repository ZIP uploads."""

from __future__ import annotations

import importlib.util
import io
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi import HTTPException

from app.repository import (
    MAX_ZIP_ENTRIES,
    MAX_ZIP_EXTRACTED_BYTES,
    MAX_ZIP_FILE_BYTES,
    extract_repository_zip,
)

NEEDED = ("fastapi", "sqlalchemy", "httpx", "pydantic")


def _make_zip(entries: list[tuple[str, bytes, int | None]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content, mode in entries:
            info = zipfile.ZipInfo(name)
            if mode is not None:
                info.external_attr = (mode & 0xFFFF) << 16
            zf.writestr(info, content)
    return buf.getvalue()


class RepositoryZipUnitTests(unittest.TestCase):
    def test_extracts_valid_files_and_prevents_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = _make_zip([("src/app.py", b"print('ok')\n", None), ("README.md", b"# App\n", None)])
            added = extract_repository_zip(root, archive, operation_key="op1")
            self.assertEqual(added, ["src/app.py", "README.md"])
            self.assertEqual((root / "src" / "app.py").read_text(encoding="utf-8"), "print('ok')\n")

            # Re-uploading with an existing file fails with 409 and preserves original content.
            overwrite_attempt = _make_zip([("new.py", b"x = 1\n", None), ("README.md", b"# Overwritten\n", None)])
            with self.assertRaises(HTTPException) as raised:
                extract_repository_zip(root, overwrite_attempt, operation_key="op2")
            self.assertEqual(raised.exception.status_code, 409)
            self.assertEqual((root / "README.md").read_text(encoding="utf-8"), "# App\n")
            self.assertFalse((root / "new.py").exists())

    def test_rejects_path_traversal_sensitive_paths_symlinks_and_unsafe_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_cases = [
                ("../escape.py", b"bad", None, 400),
                ("/abs.py", b"bad", None, 400),
                (".env", b"SECRET=1", None, 400),
                (".git/config", b"[core]", None, 400),
                ("malware.exe", b"MZ", None, 400),
                ("nested.zip", b"PK", None, 400),
                ("link.py", b"target", stat.S_IFLNK | 0o777, 400),
            ]
            for name, content, mode, expected_status in bad_cases:
                with self.subTest(name=name):
                    archive = _make_zip([(name, content, mode)])
                    with self.assertRaises(HTTPException) as raised:
                        extract_repository_zip(root, archive, operation_key="op-bad")
                    self.assertEqual(raised.exception.status_code, expected_status)
            self.assertEqual(list(root.iterdir()), [])

    def test_rejects_zip_bomb_and_excessive_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            oversized_file = _make_zip([("big.txt", b"a" * (MAX_ZIP_FILE_BYTES + 1), None)])
            with self.assertRaises(HTTPException) as raised:
                extract_repository_zip(root, oversized_file, operation_key="op-big")
            self.assertEqual(raised.exception.status_code, 413)

            too_many = _make_zip([(f"f{i}.txt", b"x", None) for i in range(MAX_ZIP_ENTRIES + 1)])
            with self.assertRaises(HTTPException) as raised:
                extract_repository_zip(root, too_many, operation_key="op-many")
            self.assertEqual(raised.exception.status_code, 413)

            # Total extracted size across multiple files > MAX_ZIP_EXTRACTED_BYTES
            per_file = 4 * 1024 * 1024
            count = (MAX_ZIP_EXTRACTED_BYTES // per_file) + 1
            total_bomb = _make_zip([(f"part{i}.txt", b"b" * per_file, None) for i in range(count)])
            with self.assertRaises(HTTPException) as raised:
                extract_repository_zip(root, total_bomb, operation_key="op-total")
            self.assertEqual(raised.exception.status_code, 413)


class RepositoryZipHttpTests(unittest.TestCase):
    @unittest.skipUnless(all(importlib.util.find_spec(name) for name in NEEDED), "API dependencies unavailable")
    def test_owner_authorization_and_repository_explorer_visibility(self):
        with tempfile.TemporaryDirectory(prefix="forge-zip-test-") as temporary:
            env = os.environ.copy()
            env.update({
                "APP_ENV": "test",
                "DATABASE_URL": f"sqlite:///{(Path(temporary) / 'db.sqlite').as_posix()}",
                "APP_DATABASE_HOST": "",
                "REDIS_URL": "redis://127.0.0.1:6379/0",
                "APP_REDIS_URL": "",
                "APP_REDIS_HOST": "",
                "JWT_SECRET_KEY": "test-signing-key-that-is-long-enough-1234567890",
                "APP_SECRET_KEY": "",
                "LLM_PROVIDER": "local",
                "LLM_API_KEY": "",
                "LLM_MODEL": "local-planner",
                "APP_HOST": "127.0.0.1",
                "APP_PORT": "18002",
                "FRONTEND_PORT": "15175",
                "STORAGE_ROOT": str(Path(temporary) / "storage"),
                "PROJECTS_DIR": str(Path(temporary) / "projects"),
                "LOGS_DIR": str(Path(temporary) / "logs"),
                "MEMORY_ENABLED": "false",
            })
            script = r'''
import io, zipfile
from fastapi.testclient import TestClient
from app.main import app
from app.db import Base, engine

Base.metadata.create_all(engine)

def make_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()

with TestClient(app) as c:
    def register(email):
        r = c.post("/api/v1/auth/register", json={"email": email, "full_name": "Test", "password": "long-test-password-12345"})
        assert r.status_code == 201, r.text
        t = c.post("/api/v1/auth/login", json={"email": email, "password": "long-test-password-12345"}).json()["access_token"]
        return {"Authorization": "Bearer " + t}

    owner = register("owner@example.invalid")
    other = register("other@example.invalid")
    proj = c.post("/api/v1/projects", headers=owner, json={"name": "Patient Portal", "description": ""}).json()
    pid = proj["id"]
    archive = make_zip([("app/service.py", "def ok():\n    return True\n"), ("README.md", "# Portal\n")])

    # Unauthenticated -> 401
    assert c.post(f"/api/v1/projects/{pid}/repository/upload-zip", content=archive).status_code == 401
    # Non-owner -> 403
    assert c.post(f"/api/v1/projects/{pid}/repository/upload-zip", headers=other, content=archive).status_code == 403

    # Owner upload -> 201 and visible in Repository Explorer endpoints
    res = c.post(f"/api/v1/projects/{pid}/repository/upload-zip", headers={**owner, "Content-Type": "application/zip"}, content=archive)
    assert res.status_code == 201, res.text
    assert res.json()["uploaded_count"] == 2

    files_res = c.get(f"/api/v1/projects/{pid}/repository/files", headers=owner)
    assert files_res.status_code == 200
    paths = [row["path"] for row in files_res.json()["files"]]
    assert set(paths) == {"README.md", "app/service.py"}, paths

    read_res = c.get(f"/api/v1/projects/{pid}/repository/file", headers=owner, params={"path": "app/service.py"})
    assert read_res.status_code == 200
    assert "return True" in read_res.json()["content"]

    # Re-upload conflict -> 409
    conflict = c.post(f"/api/v1/projects/{pid}/repository/upload-zip", headers=owner, content=archive)
    assert conflict.status_code == 409
'''
            completed = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
            self.assertEqual(completed.returncode, 0, completed.stderr + "\n" + completed.stdout)


if __name__ == "__main__":
    unittest.main()
