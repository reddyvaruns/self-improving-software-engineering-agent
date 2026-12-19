from __future__ import annotations

import json
import re
from typing import Any

from ...path_safety import is_sensitive_path, validate_relative_path
from ...redaction import contains_sensitive_value


def parse_json(text: str) -> Any:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    return json.loads(fenced.group(1) if fenced else text)


def safe_files(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise ValueError("Generated changes must be a JSON object mapping paths to file contents")
    if len(value) > 30 or sum(len(v) for v in value.values()) > 500_000:
        raise ValueError("Generated change set exceeds configured limits")
    safe: dict[str, str] = {}
    for name, content in value.items():
        if not content.strip():
            raise ValueError("Generated files must contain non-empty content")
        try:
            parts = validate_relative_path(name)
        except ValueError:
            raise ValueError(f"Generated path is not allowed: {name}") from None
        if is_sensitive_path(parts) or any(part in {".git", "node_modules", "venv", ".venv"} for part in parts):
            raise ValueError(f"Generated path is not allowed: {name}")
        if contains_sensitive_value(content):
            raise ValueError("Generated file contains a credential-like value and was discarded")
        safe["/".join(parts)] = content
    return safe


def parse_generation(text: str) -> tuple[dict[str, str], bool, str]:
    value = parse_json(text)
    if not isinstance(value, dict):
        raise ValueError("Generated response must be a JSON object")
    if value.get("no_changes") is True:
        reason = value.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("A no-change response requires a reason")
        return {}, True, reason.strip()[:1000]
    files = safe_files(value.get("files") if "files" in value else value)
    if not files:
        raise ValueError("Generation returned no candidate files")
    return files, False, ""
