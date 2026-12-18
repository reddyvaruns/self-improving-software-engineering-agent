"""Deterministic selection of allowlisted project test commands and images."""

from __future__ import annotations

from pathlib import Path

from .config import settings


def test_command(root: Path) -> tuple[str, str]:
    """Choose an internal command; repository contents never supply shell text."""
    if (root / "package.json").is_file():
        # Node dependencies are not installed dynamically in the isolated container.
        return "node:22-alpine", "npm test -- --run"
    if (root / "pytest.ini").is_file() or (root / "pyproject.toml").is_file() or any(root.rglob("test_*.py")):
        return settings.sandbox_image, "python -m pytest -p no:cacheprovider -q"
    return settings.sandbox_image, "python -m unittest discover -v"
