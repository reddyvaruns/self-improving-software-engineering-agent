"""Cross-platform validation for untrusted repository-relative paths."""

from __future__ import annotations

from pathlib import PureWindowsPath
from pathlib import Path


def validate_relative_path(value: str) -> tuple[str, ...]:
    """Return safe POSIX path components; reject ambiguous/platform-specific paths."""
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value or ":" in value:
        raise ValueError("Repository path must be a non-empty relative POSIX path")
    windows = PureWindowsPath(value)
    if windows.is_absolute() or windows.drive:
        raise ValueError("Absolute and drive-qualified paths are not allowed")
    if value.startswith("/") or value.endswith("/"):
        raise ValueError("Repository path must identify a relative file")
    parts = tuple(value.split("/"))
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("Path traversal and empty path components are not allowed")
    return parts


def is_sensitive_path(parts: tuple[str, ...]) -> bool:
    """Conservative secret/config exclusions for repository copies and edits."""
    exact_files = {
        "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "known_hosts",
        "authorized_keys", "credentials", "credentials.json", ".netrc",
        ".npmrc", ".pypirc", "secrets.json", "secrets.yaml", "secrets.yml",
    }
    sensitive_dirs = {".ssh", ".aws", ".azure", ".gnupg", ".kube"}
    for component in parts:
        lowered = component.lower()
        if lowered in sensitive_dirs or lowered in exact_files:
            return True
        if lowered == ".env" or lowered.startswith(".env.") or lowered.startswith(".env-"):
            return True
        if lowered.startswith(".agent-write-"):
            return True
    return False


def is_link_or_junction(path: Path) -> bool:
    """Detect symlinks and Windows directory junctions without following them."""
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction and is_junction())
    except OSError:
        return True
