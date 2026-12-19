from __future__ import annotations

import json

from .....agent.providers import ChatProvider, LocalPlanningFallback, ProviderUnavailable
from .....agents.shared.output_validation import parse_json
from .....agents.shared.outputs import CodeReviewOutput
from .....redaction import redact_sensitive
from .....self_improvement.runtime import active_prompt
from .prompts import REVIEW_POLICY, SYSTEM_PROMPT


def run(provider: ChatProvider, candidate_files: dict[str, str], tests: dict,
        generation_status: str, no_changes: bool,
        no_change_reason: str = "") -> CodeReviewOutput:
    if generation_status == "blocked":
        return {"review": "Code review was not run because code generation was blocked.",
                "review_status": "skipped", "review_findings": ["No validated candidate was produced."],
                "needs_approval": False, "_stage_status": "skipped"}
    if no_changes:
        return {"review": "No changes proposed: " + (no_change_reason or "The provider found no required changes."),
                "review_status": "skipped", "review_findings": [], "needs_approval": False,
                "_stage_status": "skipped"}
    if tests.get("status") != "passed" or tests.get("passed") is not True:
        return {"review": "Code review blocked because isolated sandbox tests did not pass.",
                "review_status": "blocked", "review_findings": [REVIEW_POLICY], "needs_approval": False,
                "_stage_status": "blocked"}
    if not candidate_files:
        return {"review": "Code review blocked because the candidate set is empty.",
                "review_status": "blocked", "review_findings": ["The candidate change set is empty."],
                "needs_approval": False, "_stage_status": "blocked"}
    if isinstance(provider, LocalPlanningFallback):
        return {"review": "Code review blocked because no review-capable provider is configured.",
                "review_status": "blocked", "review_findings": ["Independent review is unavailable."],
                "needs_approval": False, "_stage_status": "blocked"}
    prompt = ("Review this candidate change after its isolated tests passed. Report only actionable issues. "
              "A finding must name a real defect and, when possible, one candidate path.\nTest result: passed\nCandidate:\n"
              + redact_sensitive(json.dumps(candidate_files, ensure_ascii=False)[:450_000]))
    last_error = ""
    for attempt in range(2):
        try:
            raw = provider.complete(active_prompt("code_review.system_prompt", SYSTEM_PROMPT), prompt)
            result = parse_json(raw)
            raw_findings = result.get("findings") if isinstance(result, dict) else None
            if not isinstance(raw_findings, list) or len(raw_findings) > 50:
                raise ValueError("Review response must contain a bounded findings array")
            normalized: list[str] = []
            blocked = False
            for item in raw_findings:
                if not isinstance(item, dict):
                    raise ValueError("Review finding must be an object")
                severity, issue = item.get("severity"), item.get("issue")
                if severity not in {"critical", "high", "medium", "low", "info"} or not isinstance(issue, str) or not issue.strip():
                    raise ValueError("Review finding has an invalid severity or issue")
                file_path = item.get("file", "")
                if isinstance(file_path, str) and file_path.startswith("./"):
                    file_path = file_path[2:]
                if file_path and file_path not in candidate_files:
                    raise ValueError("Review finding references a path outside the candidate")
                if severity in {"critical", "high"}:
                    blocked = True
                normalized.append(f"{severity.upper()}: {issue.strip()[:1000]}" + (f" [{file_path}]" if file_path else ""))
            review_status = "rejected" if blocked else "passed"
            summary = f"Independently reviewed {len(candidate_files)} proposed file change(s)."
            summary += " High-severity findings block approval." if blocked else " Project owner approval is still required."
            if normalized:
                summary += " " + " ".join(normalized)
            return {"review": summary, "review_status": review_status, "review_findings": normalized,
                    "needs_approval": not blocked, "_stage_status": "failed" if blocked else "completed"}
        except ProviderUnavailable as exc:
            reason = f"{type(exc).__name__}: {str(exc)[:200]}"
            return {"review": f"Code review blocked because a valid independent review was unavailable ({reason}).",
                    "review_status": "blocked", "review_findings": ["Independent review did not return a valid structured result."],
                    "needs_approval": False, "_stage_status": "blocked", "_stage_reason": reason}
        except (ValueError, TypeError) as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
            if attempt == 0:
                valid_paths = ", ".join(sorted(candidate_files))
                prompt += (
                    "\nYour previous response did not match the required JSON schema. "
                    'Return ONLY a single valid JSON object: {"findings":[{"severity":"critical|high|medium|low|info","issue":"specific finding","file":"exact candidate path or empty"}]}. '
                    f"Valid candidate_files paths: {valid_paths}."
                )
                continue
    return {"review": f"Code review blocked because a valid independent review was unavailable ({last_error}).",
            "review_status": "blocked", "review_findings": ["Independent review did not return a valid structured result."],
            "needs_approval": False, "_stage_status": "blocked", "_stage_reason": last_error}
