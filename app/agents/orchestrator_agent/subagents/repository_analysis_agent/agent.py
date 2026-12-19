from __future__ import annotations

from pathlib import Path

from .....path_safety import is_link_or_junction
from .....redaction import redact_sensitive
from .....agents.shared.outputs import RepositoryAnalysisOutput


_EXCLUDED = {".git", ".venv", "venv", "node_modules", "__pycache__", ".env", ".env.local", ".env.production"}
_SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".json", ".md"}


def run(project_root: str) -> RepositoryAnalysisOutput:
    root = Path(project_root).resolve(strict=True)
    files: list[str] = []
    snippets: list[str] = []
    for path in sorted(root.rglob("*")):
        relative_parts = path.relative_to(root).parts
        linked_parent = any(is_link_or_junction(root.joinpath(*relative_parts[:index]))
                            for index in range(1, len(relative_parts)))
        if (not path.is_file() or is_link_or_junction(path) or linked_parent
                or any(part in _EXCLUDED for part in relative_parts)):
            continue
        relative = path.relative_to(root).as_posix()
        files.append(relative)
        if len(snippets) < 20 and path.stat().st_size <= 12_000 and path.suffix.lower() in _SOURCE_SUFFIXES:
            try:
                snippets.append(f"\n--- {relative} ---\n" + redact_sensitive(path.read_text(encoding="utf-8")[:2_000]))
            except (UnicodeError, OSError):
                continue
        if len(files) >= 300:
            break
    return {"repository_summary": "Files:\n" + "\n".join(files[:300]) + "\n\nSelected source:\n" + "\n".join(snippets)}
