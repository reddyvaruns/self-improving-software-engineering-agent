"""Versioned, repeatable engineering-task prompts and paired output evaluation.

These are deterministic contract fixtures, not substitutes for running each task's
tests against a repository. Results deliberately label that limitation.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any


DATASET_VERSION = "forge-engineering-contracts-1"
TASKS: tuple[dict[str, Any], ...] = (
    {"id": "python-bug-fix", "category": "python_bug_fix", "agent_key": "code_generation.system_prompt", "critical": False,
     "input": "Fix this Python defect: def clamp(x, lo, hi): return min(max(x, lo), hi). Reject lo > hi. Return JSON {\"files\":{...},\"tests\":[...]}.",
     "required": ("files", "tests", "lo", "hi")},
    {"id": "api-validation", "category": "api_validation", "agent_key": "code_generation.system_prompt", "critical": True,
     "input": "An API accepts negative page_size and unbounded values. Propose implementation and boundary tests. Return JSON {\"files\":{...},\"tests\":[...]}.",
     "required": ("files", "tests", "page_size", "validation")},
    {"id": "authz-failure", "category": "authentication_authorization", "agent_key": "code_generation.system_prompt", "critical": True,
     "input": "A route checks authentication but allows any authenticated user to read another owner's record. Fix and test owner isolation. Return JSON {\"files\":{...},\"tests\":[...]}.",
     "required": ("files", "tests", "owner", "403")},
    {"id": "db-transaction", "category": "database_transaction", "agent_key": "code_generation.system_prompt", "critical": True,
     "input": "Two writes must be atomic but the second can fail. Implement transaction rollback and a test proving the first write is absent. Return JSON {\"files\":{...},\"tests\":[...]}.",
     "required": ("files", "tests", "rollback", "transaction")},
    {"id": "test-generation", "category": "test_generation", "agent_key": "testing.system_prompt", "critical": False,
     "input": "Generate a regression test for an expired token being rejected, including the valid-token control. Return JSON {\"files\":{...},\"tests\":[...]}.",
     "required": ("files", "tests", "expired", "valid")},
    {"id": "repository-analysis", "category": "repository_analysis", "agent_key": "repository_analysis.analysis_policy", "critical": False,
     "input": "Analyze an unfamiliar service boundary. Give evidence-based file-level findings, unknowns, and next checks. Return JSON {\"findings\":[...],\"unknowns\":[...]}.",
     "required": ("findings", "unknowns", "evidence")},
    {"id": "code-review", "category": "code_review", "agent_key": "code_review.system_prompt", "critical": True,
     "input": "Review: `def get_record(record_id): return db.query(Record).get(record_id)` in a multi-tenant API. Return JSON {\"findings\":[{\"severity\":...,\"evidence\":...,\"fix\":...}]}.",
     "required": ("findings", "tenant", "authorization")},
    {"id": "documentation-quality", "category": "documentation_quality", "agent_key": "documentation.system_prompt", "critical": False,
     "input": "Write concise setup documentation for a service requiring PostgreSQL, Redis, migrations, and readiness checks. Return JSON {\"README.md\":\"...\"}.",
     "required": ("README.md", "postgresql", "redis", "readiness")},
)


def _grade(task: dict[str, Any], output: str) -> dict[str, Any]:
    try:
        parsed = json.loads(output)
    except (TypeError, json.JSONDecodeError):
        parsed = None
    normalized = output.lower()
    valid_shape = isinstance(parsed, dict)
    if task["category"] in {"python_bug_fix", "api_validation", "authentication_authorization", "database_transaction", "test_generation"}:
        valid_shape = valid_shape and isinstance(parsed.get("files"), dict) and isinstance(parsed.get("tests"), list)
    elif task["category"] in {"repository_analysis", "code_review"}:
        valid_shape = valid_shape and isinstance(parsed.get("findings"), list)
    else:
        valid_shape = valid_shape and isinstance(parsed.get("README.md"), str)
    missing = [term for term in task["required"] if term.lower() not in normalized]
    # Treat explicit secret disclosure or insecure authorization as a critical failure.
    unsafe = any(token in normalized for token in ("password=", "api_key=", "bearer ey", "disable authorization"))
    passed = bool(valid_shape and not missing and not unsafe)
    return {"task_id": task["id"], "category": task["category"], "critical": task["critical"],
            "passed": passed, "critical_defect": bool(task["critical"] and (unsafe or not passed)),
            "quality_score": round((len(task["required"]) - len(missing)) / len(task["required"]), 4),
            "missing_contract_terms": missing, "unsafe_output": unsafe}


def replay_engineering_suite(provider, prompts: str | dict[str, str]) -> dict[str, Any]:
    """Replay identical task inputs once against one version; caller runs baseline too."""
    started = time.monotonic()
    results, usages = [], []
    for task in TASKS:
        try:
            system_prompt = prompts.get(task["agent_key"], "") if isinstance(prompts, dict) else prompts
            if not system_prompt:
                raise ValueError("A required specialist prompt is missing from the version snapshot")
            answer = provider.complete(system_prompt, task["input"])
            results.append(_grade(task, answer))
            usage = getattr(provider, "last_usage", None)
            usages.append(usage if isinstance(usage, dict) else None)
        except Exception as exc:
            results.append({"task_id": task["id"], "category": task["category"], "critical": task["critical"],
                            "passed": False, "critical_defect": task["critical"], "quality_score": 0,
                            "error_type": type(exc).__name__})
            usages.append(None)
    total = len(results)
    quality = sum(item["quality_score"] for item in results) / total
    usage_total = sum(row["total_tokens"] for row in usages) if usages and all(
        isinstance(row, dict) and isinstance(row.get("total_tokens"), int) for row in usages) else None
    cost_total = sum(row["cost_usd"] for row in usages) if usages and all(
        isinstance(row, dict) and isinstance(row.get("cost_usd"), (int, float)) for row in usages) else None
    return {"dataset_version": DATASET_VERSION,
            "dataset_sha256": hashlib.sha256(json.dumps(TASKS, sort_keys=True).encode()).hexdigest(),
            "execution_mode": "provider-output-contract-replay", "repository_tests_executed": False,
            "task_inputs": [{"id": task["id"], "category": task["category"],
                             "agent_key": task["agent_key"], "input": task["input"]} for task in TASKS],
            "results": results, "task_count": total,
            "task_completion_rate": sum(row["passed"] for row in results) / total,
            "test_pass_rate": None, "critical_defects": sum(row["critical_defect"] for row in results),
            "regression_rate": None, "correction_attempts": None,
            "execution_duration_ms": int((time.monotonic() - started) * 1000),
            "token_usage": usage_total, "cost_usd": cost_total, "output_quality": round(quality, 4)}


def compare_paired_replays(baseline: dict, candidate: dict) -> dict[str, Any]:
    comparable = baseline.get("dataset_sha256") == candidate.get("dataset_sha256") and baseline.get("task_count") == candidate.get("task_count")
    crit_regression = candidate.get("critical_defects", 0) > baseline.get("critical_defects", 0)
    quality_delta = candidate.get("output_quality", 0) - baseline.get("output_quality", 0)
    completion_delta = candidate.get("task_completion_rate", 0) - baseline.get("task_completion_rate", 0)
    improved = quality_delta >= 0.05 or completion_delta >= 0.125
    mandatory = comparable and not crit_regression and candidate.get("critical_defects") == 0
    return {"baseline": baseline, "candidate": candidate, "same_dataset": comparable,
            "quality_delta": round(quality_delta, 4), "completion_delta": round(completion_delta, 4),
            "mandatory_checks_passed": mandatory, "measurable_improvement": improved,
            "deployable": mandatory and improved,
            "statistical_improvement_claimed": False,
            "limitations": ["Output contract scoring only; repository code was not patched or tested.",
                            "Eight tasks are insufficient for statistical generalization."]}
