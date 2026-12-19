"""Filesystem-backed project repository metadata with strict root containment."""

from __future__ import annotations

import difflib
import hashlib
import io
import json
import os
import shutil
import stat
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .path_safety import is_link_or_junction, is_sensitive_path, validate_relative_path

SKIP_PARTS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}
SKIP_NAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"}
MAX_ZIP_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_ZIP_EXTRACTED_BYTES = 50 * 1024 * 1024
MAX_ZIP_FILE_BYTES = 5 * 1024 * 1024
MAX_ZIP_ENTRIES = 500
MAX_ZIP_COMPRESSION_RATIO = 100
UNSAFE_UPLOAD_EXTENSIONS = {
    ".exe", ".dll", ".so", ".dylib", ".bin", ".msi", ".app", ".deb", ".rpm",
    ".dmg", ".iso", ".jar", ".war", ".class", ".pyc", ".pyo", ".whl",
    ".zip", ".tar", ".gz", ".7z", ".rar", ".docm", ".xlsm", ".pptm",
    ".vbs", ".scr", ".com", ".pif",
}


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
    cursor = base
    for part in parts:
        cursor = cursor / part
        if is_link_or_junction(cursor):
            _http_error(400, "Repository path contains a symbolic link or junction")
    target = base.joinpath(*parts).resolve()
    if base != target and base not in target.parents:
        _http_error(400, "Repository path escapes the project root")
    resolved_parts = target.relative_to(base).parts
    if any(part in SKIP_PARTS or part in SKIP_NAMES for part in resolved_parts) or is_sensitive_path(tuple(resolved_parts)):
        _http_error(403, "Access to this repository path is disabled")
    return target


def _open_parent_fd(root: Path, parent_parts: tuple[str, ...], *, create: bool = False) -> int:
    """Open a project directory chain without following links (POSIX)."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(root.resolve(strict=True), flags)
    try:
        for component in parent_parts:
            try:
                child = os.open(component, flags, dir_fd=descriptor)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(component, dir_fd=descriptor)
                child = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


def _open_project_file(root: Path, relative: str) -> int:
    """Open a validated regular file, pinning each POSIX path component."""
    path = project_file(root, relative)
    parts = path.relative_to(root.resolve(strict=True)).parts
    if os.name != "nt" and hasattr(os, "supports_dir_fd") and os.open in os.supports_dir_fd:
        parent = _open_parent_fd(root, tuple(parts[:-1]))
        try:
            descriptor = os.open(parts[-1], os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=parent)
        finally:
            os.close(parent)
    else:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
        # Revalidate after opening on platforms without directory-relative opens.
        if project_file(root, relative) != path:
            os.close(descriptor)
            _http_error(400, "Repository path changed while opening the file")
    if not __import__("stat").S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        _http_error(415, "Repository entry is not a regular file")
    return descriptor


def _atomic_write_project_file(root: Path, relative: str, content: bytes, operation_key: str) -> None:
    parts = validate_relative_path(relative)
    target = project_file(root, relative)
    if os.name != "nt" and os.open in os.supports_dir_fd and os.replace in os.supports_dir_fd:
        parent = _open_parent_fd(root, parts[:-1], create=True)
        temp_name = f".agent-write-{operation_key}-{hashlib.sha256(relative.encode('utf-8')).hexdigest()[:16]}.tmp"
        try:
            descriptor = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                                 getattr(os, "O_NOFOLLOW", 0), 0o600, dir_fd=parent)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, parts[-1], src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
        finally:
            try:
                os.unlink(temp_name, dir_fd=parent)
            except FileNotFoundError:
                pass
            os.close(parent)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        project_file(root, relative)
        temp = target.parent / f".agent-write-{operation_key}-{hashlib.sha256(relative.encode('utf-8')).hexdigest()[:16]}.tmp"
        descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                             getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        project_file(root, relative)
        os.replace(temp, target)


def _remove_project_file(root: Path, relative: str) -> None:
    parts = validate_relative_path(relative)
    target = project_file(root, relative)
    if os.name != "nt" and os.open in os.supports_dir_fd and os.unlink in os.supports_dir_fd:
        parent = _open_parent_fd(root, parts[:-1])
        try:
            try:
                os.unlink(parts[-1], dir_fd=parent)
            except FileNotFoundError:
                pass
        finally:
            os.close(parent)
    else:
        project_file(root, relative)
        target.unlink(missing_ok=True)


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
    try:
        descriptor = _open_project_file(root, relative)
        with os.fdopen(descriptor, "rb") as stream:
            if os.fstat(stream.fileno()).st_size > 1_000_000:
                _http_error(413, "File is too large to preview")
            content = stream.read(1_000_001)
            if len(content) > 1_000_000:
                _http_error(413, "File is too large to preview")
            return content.decode("utf-8")
    except FileNotFoundError:
        _http_error(404, "File not found")
    except UnicodeError:
        _http_error(415, "File is not UTF-8 text")


def change_diff(root: Path, files: dict[str, str]) -> str:
    output: list[str] = []
    for relative, content in files.items():
        target = project_file(root, relative)
        if target.exists():
            descriptor = _open_project_file(root, relative)
            with os.fdopen(descriptor, "rb") as stream:
                before = stream.read().decode("utf-8").splitlines(keepends=True)
        else:
            before = []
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
            parts = validate_relative_path(relative)
            if os.name != "nt" and os.open in os.supports_dir_fd and os.unlink in os.supports_dir_fd:
                parent = _open_parent_fd(root, parts[:-1], create=False)
                try:
                    os.unlink(temporary.name, dir_fd=parent)
                except FileNotFoundError:
                    pass
                finally:
                    os.close(parent)
            else:
                project_file(root, relative)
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
                descriptor = _open_project_file(base, relative)
                with os.fdopen(descriptor, "rb") as source, backup.open("wb") as destination:
                    shutil.copyfileobj(source, destination, length=64 * 1024)
        operation_temp = snapshot / "operation.sha256.tmp"
        operation_temp.write_text(digest, encoding="ascii")
        os.replace(operation_temp, digest_path)
        manifest_temp = snapshot / "manifest.json.tmp"
        manifest_temp.write_text(json.dumps(manifest), encoding="utf-8")
        os.replace(manifest_temp, manifest_path)
        for relative, content in files.items():
            _atomic_write_project_file(base, relative, content.encode("utf-8"), snapshot.name)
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
            _atomic_write_project_file(base, relative, backup.read_bytes(), snapshot.name)
        elif target.exists():
            _remove_project_file(base, relative)


def extract_repository_zip(root: Path, archive_bytes: bytes, *, operation_key: str) -> list[str]:
    """Validate and atomically extract a repository ZIP into root without overwriting existing files."""
    if not archive_bytes:
        _http_error(400, "Uploaded ZIP file is empty")
    if len(archive_bytes) > MAX_ZIP_UPLOAD_BYTES:
        _http_error(413, "Uploaded ZIP file exceeds size limit")
    base = root.resolve(strict=True)
    staged: list[tuple[str, bytes]] = []
    seen_paths: set[str] = set()
    total_extracted = 0
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as archive:
            for info in archive.infolist():
                if stat.S_ISLNK(info.external_attr >> 16):
                    _http_error(400, "ZIP archive contains symbolic links, which are not allowed")
                if info.is_dir():
                    continue
                if len(staged) >= MAX_ZIP_ENTRIES:
                    _http_error(413, "ZIP archive contains too many files")
                try:
                    parts = validate_relative_path(info.filename)
                except ValueError:
                    _http_error(400, f"ZIP archive contains an invalid path: {info.filename}")
                if any(part in SKIP_PARTS or part in SKIP_NAMES for part in parts) or is_sensitive_path(parts):
                    _http_error(400, f"ZIP archive contains a restricted path: {info.filename}")
                relative = "/".join(parts)
                if relative in seen_paths:
                    _http_error(400, f"ZIP archive contains duplicate path: {relative}")
                seen_paths.add(relative)
                suffix = Path(parts[-1]).suffix.lower()
                if suffix in UNSAFE_UPLOAD_EXTENSIONS:
                    _http_error(400, f"Unsafe file type is not allowed: {relative}")
                if info.file_size > MAX_ZIP_FILE_BYTES:
                    _http_error(413, f"Extracted file exceeds size limit: {relative}")
                if info.compress_size > 0 and info.file_size > 1024 * 1024 and (info.file_size / info.compress_size) > MAX_ZIP_COMPRESSION_RATIO:
                    _http_error(413, "ZIP archive compression ratio exceeds safety limit")
                target = project_file(base, relative)
                if target.exists():
                    _http_error(409, f"File already exists in repository: {relative}")
                chunks: list[bytes] = []
                file_bytes = 0
                with archive.open(info, "r") as member:
                    while True:
                        chunk = member.read(64 * 1024)
                        if not chunk:
                            break
                        file_bytes += len(chunk)
                        total_extracted += len(chunk)
                        if file_bytes > MAX_ZIP_FILE_BYTES or total_extracted > MAX_ZIP_EXTRACTED_BYTES:
                            _http_error(413, "ZIP archive exceeds extracted size limit")
                        chunks.append(chunk)
                staged.append((relative, b"".join(chunks)))
    except zipfile.BadZipFile:
        _http_error(400, "Uploaded file is not a valid ZIP archive")
    if not staged:
        _http_error(400, "ZIP archive does not contain any extractable files")
    for relative, content in staged:
        _atomic_write_project_file(base, relative, content, operation_key)
    return [relative for relative, _ in staged]
