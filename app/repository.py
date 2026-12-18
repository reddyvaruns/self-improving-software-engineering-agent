"""Filesystem-backed project repository metadata with strict root containment."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .path_safety import is_link_or_junction, is_sensitive_path, validate_relative_path

SKIP_PARTS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}
SKIP_NAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"}


def _http_error(status_code: int, detail: str):
    try:
        from fastapi import HTTPException
    except ImportError:
        raise ValueError(detail) from None
    raise HTTPException(status_code, detail)


def project_file(root: Path, relative: str) -> Path:
    try:
        parts = validate_relative_path(relative)
    except ValueError:
        _http_error(400, "Invalid repository path")
    if any(part in SKIP_PARTS or part in SKIP_NAMES for part in parts) or is_sensitive_path(parts):
        _http_error(403, "Access to this repository path is disabled")
    base = root.resolve(strict=True)
    target = base.joinpath(*parts).resolve()
    if base != target and base not in target.parents:
        _http_error(400, "Repository path escapes the project root")
    resolved_parts = target.relative_to(base).parts
    if any(part in SKIP_PARTS or part in SKIP_NAMES for part in resolved_parts) or is_sensitive_path(tuple(resolved_parts)):
        _http_error(403, "Access to this repository path is disabled")
    return target


def list_files(root: Path, *, limit: int = 1000) -> list[dict[str, int | str]]:
    base = root.resolve(strict=True)
    result: list[dict[str, int | str]] = []
    for path in sorted(base.rglob("*")):
        relative = path.relative_to(base)
        linked_parent = any(is_link_or_junction(base.joinpath(*relative.parts[:index]))
                            for index in range(1, len(relative.parts)))
        if any(part in SKIP_PARTS or part in SKIP_NAMES for part in relative.parts) or linked_parent or is_link_or_junction(path) or not path.is_file():
            continue
        result.append({"path": relative.as_posix(), "size": path.stat().st_size})
        if len(result) >= limit:
            break
    return result


def read_file(root: Path, relative: str) -> str:
    path = project_file(root, relative)
    if not path.is_file():
        _http_error(404, "File not found")
    if path.stat().st_size > 1_000_000:
        _http_error(413, "File is too large to preview")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeError:
        _http_error(415, "File is not UTF-8 text")


def change_diff(root: Path, files: dict[str, str]) -> str:
    output: list[str] = []
    for relative, content in files.items():
        target = project_file(root, relative)
        before = target.read_text(encoding="utf-8").splitlines(keepends=True) if target.exists() else []
        after = content.splitlines(keepends=True)
        output.extend(difflib.unified_diff(before, after, fromfile="a/" + relative, tofile="b/" + relative))
    return "".join(output)[:100_000]


def _approval_temp_path(target: Path, snapshot_name: str, relative: str) -> Path:
    suffix = hashlib.sha256(relative.encode("utf-8")).hexdigest()[:16]
    return target.parent / f".agent-write-{snapshot_name}-{suffix}.tmp"


def _cleanup_approval_temps(root: Path, files: dict[str, str], snapshot_name: str) -> None:
    for relative in files:
        target = project_file(root, relative)
        temporary = _approval_temp_path(target, snapshot_name, relative)
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def apply_approved_files(root: Path, files: dict[str, str], backup_root: Path, task_id: str,
                         *, snapshot_name: str | None = None) -> Path:
    base = root.resolve(strict=True)
    if not isinstance(files, dict) or not files or len(files) > 30 or any(
        not isinstance(name, str) or not isinstance(content, str) for name, content in files.items()
    ) or sum(len(content) for content in files.values()) > 500_000:
        raise ValueError("Approved file change set is invalid or exceeds its size limit")
    backup_root.mkdir(parents=True, exist_ok=True)
    if snapshot_name is not None and (not snapshot_name or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in snapshot_name)):
        raise ValueError("Snapshot identifier is invalid")
    snapshot = backup_root / (snapshot_name or f"{task_id}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}")
    if backup_root.resolve() not in snapshot.resolve().parents:
        raise ValueError("Snapshot path escapes its version directory")
    digest = hashlib.sha256(json.dumps(sorted((name, hashlib.sha256(content.encode("utf-8")).hexdigest())
                                              for name, content in files.items()), separators=(",", ":")).encode()).hexdigest()
    manifest_path = snapshot / "manifest.json"
    digest_path = snapshot / "operation.sha256"
    if snapshot.exists():
        if not manifest_path.is_file() or not digest_path.is_file():
            # No project files are modified until both journal files are atomically in place.
            shutil.rmtree(snapshot)
        else:
            if digest_path.read_text(encoding="ascii").strip() != digest:
                raise ValueError("Snapshot identifier is already bound to a different operation")
            prior_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(prior_manifest, dict) or set(prior_manifest) != set(files):
                raise ValueError("Approval recovery journal does not match its file change set")
            already_applied = True
            for relative, content in files.items():
                target = project_file(base, relative)
                candidate_matches = target.is_file() and target.read_bytes() == content.encode("utf-8")
                original_existed = prior_manifest[relative]
                backup = snapshot / relative
                if original_existed:
                    if not backup.is_file():
                        raise ValueError("Approval recovery backup is incomplete")
                    original_matches = target.is_file() and target.read_bytes() == backup.read_bytes()
                else:
                    original_matches = not target.exists()
                if not candidate_matches and not original_matches:
                    raise ValueError("Project changed after interrupted approval; manual recovery is required")
                if not candidate_matches:
                    already_applied = False
            if already_applied:
                return snapshot
            _cleanup_approval_temps(base, files, snapshot.name)
            restore_snapshot(base, snapshot)
    else:
        snapshot.mkdir(parents=True, exist_ok=False)
    manifest: dict[str, bool] = {}
    try:
        # Save all originals and an operation journal before changing any project file.
        for relative, content in files.items():
            target = project_file(base, relative)
            manifest[relative] = target.exists()
            if target.exists():
                backup = snapshot / relative
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup)
        operation_temp = snapshot / "operation.sha256.tmp"
        operation_temp.write_text(digest, encoding="ascii")
        os.replace(operation_temp, digest_path)
        manifest_temp = snapshot / "manifest.json.tmp"
        manifest_temp.write_text(json.dumps(manifest), encoding="utf-8")
        os.replace(manifest_temp, manifest_path)
        for relative, content in files.items():
            target = project_file(base, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary_file = _approval_temp_path(target, snapshot.name, relative)
            descriptor = os.open(temporary_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                                 getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content.encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_file, target)
        return snapshot
    except Exception:
        if manifest_path.is_file():
            _cleanup_approval_temps(base, files, snapshot.name)
            restore_snapshot(base, snapshot)
        else:
            shutil.rmtree(snapshot, ignore_errors=True)
        raise


def restore_snapshot(root: Path, snapshot: Path) -> None:
    base = root.resolve(strict=True)
    snapshot = snapshot.resolve(strict=True)
    manifest_path = snapshot / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("Snapshot manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or len(manifest) > 100:
        raise ValueError("Snapshot manifest is invalid")
    for relative, existed in manifest.items():
        target = project_file(base, relative)
        backup = (snapshot / relative).resolve()
        if snapshot not in backup.parents and backup != snapshot:
            raise ValueError("Snapshot path escapes its version directory")
        if existed:
            if not backup.is_file():
                raise ValueError("Snapshot file is missing")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup, target)
        elif target.exists():
            target.unlink()
