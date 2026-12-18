"""Conservative secret redaction before prompts, memory writes, or API persistence."""

from __future__ import annotations

import re

_ASSIGNMENT = re.compile(
    r"(?i)(\b(?:api[_-]?key|client[_-]?secret|app[_-]?secret|jwt[_-]?secret|password|passwd|access[_-]?token|refresh[_-]?token)\b\s*[:=]\s*)(?:['\"])?([^\s'\"`,;]{12,})(?:['\"])?"
)
_BEARER = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{16,}")
_TOKEN = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b")


def redact_sensitive(text: str) -> str:
    text = _ASSIGNMENT.sub(lambda match: match.group(1) + "[REDACTED]", text)
    text = _BEARER.sub(lambda match: match.group(1) + "[REDACTED]", text)
    return _TOKEN.sub("[REDACTED]", text)


def contains_sensitive_value(text: str) -> bool:
    return redact_sensitive(text) != text
