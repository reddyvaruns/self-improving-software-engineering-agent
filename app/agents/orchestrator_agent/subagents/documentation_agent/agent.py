from __future__ import annotations

import re

from .....agent.providers import ChatProvider, LocalPlanningFallback, ProviderUnavailable
from .....agents.shared.output_validation import parse_json, safe_files
from .....agents.shared.outputs import DocumentationOutput
from .....redaction import redact_sensitive
from .....self_improvement.runtime import active_prompt
from .prompts import DOCUMENT_REQUEST, SYSTEM_PROMPT


_DOC_REQUEST = re.compile(r"\b(document(?:ation)?|readme|api docs|technical docs|architecture docs)\b", re.I)
_DOC_AFFECTING_PATH = re.compile(r"(^|/)(api|routes|schemas|config|models|database|deployment)(/|\.|$)", re.I)


def _is_document(path: str) -> bool:
    lowered = path.lower()
    return lowered.endswith((".md", ".rst", ".adoc")) or "/docs/" in f"/{lowered}/" or lowered.startswith("docs/")


def run(provider: ChatProvider, request: str, candidate_files: dict[str, str],
        repository_summary: str) -> DocumentationOutput:
    explicit = bool(_DOC_REQUEST.search(request))
    required = explicit or any(_DOC_AFFECTING_PATH.search(path.replace("\\", "/")) for path in candidate_files)
    existing_docs = {path: content for path, content in candidate_files.items() if _is_document(path)}
    if not required:
        return {"documentation": {"status": "not_required", "files": []}, "_stage_status": "skipped"}
    if existing_docs:
        return {"documentation": {"status": "updated", "files": sorted(existing_docs)}, "_stage_status": "completed"}
    if isinstance(provider, LocalPlanningFallback) or not getattr(provider, "name", ""):
        return {"documentation": {"status": "missing", "files": [], "reason": "Documentation is required but no provider is configured."},
                "_stage_status": "blocked"}
    prompt = (DOCUMENT_REQUEST + " Task:\n" + redact_sensitive(request)
              + "\nCandidate paths:\n" + "\n".join(sorted(candidate_files))
              + "\nRepository context:\n" + redact_sensitive(repository_summary[:8_000]))
    last_error = ""
    for attempt in range(2):
        try:
            raw = provider.complete(active_prompt("documentation.system_prompt", SYSTEM_PROMPT), prompt)
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError("Documentation agent returned an empty response")
            docs = safe_files(parse_json(raw))
            if not docs or any(not _is_document(path) for path in docs):
                raise ValueError("Documentation agent returned no valid documentation files")
            return {"documentation": {"status": "generated", "files": sorted(docs), "candidate_files": docs},
                    "_stage_status": "completed"}
        except ProviderUnavailable as exc:
            reason = f"Documentation update failed (ProviderUnavailable: {str(exc)[:200]})."
            return {"documentation": {"status": "incomplete", "files": [], "reason": reason},
                    "_stage_status": "blocked", "_stage_reason": reason}
        except (ValueError, TypeError) as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
            if attempt == 0:
                prompt += (
                    "\nYour previous response did not match the required JSON schema. "
                    "Return ONLY one valid JSON object mapping documentation paths such as README.md or docs/README.md "
                    "to complete Markdown contents."
                )
                continue
    reason = f"Documentation generation incomplete after validation retries ({last_error})."
    return {
        "documentation": {
            "status": "incomplete",
            "files": [],
            "reason": reason
        },
        "_stage_status": "blocked",
        "_stage_reason": reason
    }
