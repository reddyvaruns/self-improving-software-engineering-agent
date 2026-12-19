"""Evidence-linked root cause analysis over redacted persisted incidents."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
from typing import Iterable

from ..models import AgentIncident


STAGE_AGENT = {
    "analyze": "requirement_analysis", "requirement_analysis": "requirement_analysis",
    "repository_analysis": "repository_analysis", "inspect": "repository_analysis",
    "plan": "planning", "generate": "code_generation", "correct": "code_generation",
    "test": "testing", "sandbox": "testing", "documentation": "documentation", "review": "code_review",
}
PROMPT_TARGETS = {"requirement_analysis", "planning", "code_generation", "testing", "code_review", "documentation"}


def analyze_root_cause(incidents: Iterable[AgentIncident], traces: Iterable[dict] = ()) -> dict:
    rows = list(incidents)
    trace_rows = list(traces)
    if not rows:
        raise ValueError("Root-cause analysis requires persisted incident evidence")
    stage_counts = Counter(str(row.stage or "workflow") for row in rows)
    error_counts = Counter(str((row.evidence or {}).get("error_type", "UnknownError")) for row in rows)
    stage, stage_count = stage_counts.most_common(1)[0]
    error_type, error_count = error_counts.most_common(1)[0]
    category = Counter(row.category for row in rows).most_common(1)[0][0]
    agent = STAGE_AGENT.get(stage, "workflow_orchestration")
    responsible_prompt = f"{agent}.system_prompt" if agent in PROMPT_TARGETS else None
    if category == "provider_failure" or error_type == "ProviderUnavailable":
        cause = "The configured language model provider or its response contract is failing during this stage."
        mechanism = "provider_or_response_contract"
    elif category == "sandbox_failure" or "sandbox" in error_type.lower() or "docker" in error_type.lower():
        cause = "The isolated test execution service is unavailable or is not completing its bounded run."
        mechanism = "sandbox_execution"
    else:
        cause = f"Repeated {error_type} failures originate in the {stage} workflow stage."
        mechanism = "repeated_stage_failure"
    total = len({row.task_id for row in rows})
    confidence = min(0.99, round(0.55 + 0.1 * max(total - 1, 0)
                                 + 0.2 * (stage_count / total if total else 0)
                                 + 0.1 * (error_count / total if total else 0), 3))
    refs = []
    for row in rows:
        # Stable opaque reference permits audit linkage without disclosing task/project IDs.
        ref = sha256(("forge-evidence:" + row.id).encode()).hexdigest()[:20]
        refs.append({"evidence_ref": ref, "category": row.category, "stage": row.stage,
                     "status": (row.evidence or {}).get("status", "failed"),
                     "error_type": (row.evidence or {}).get("error_type", "UnknownError")})
    trace_refs = []
    for trace in trace_rows:
        ref = sha256(("forge-trace:" + str(trace.get("event_id", ""))).encode()).hexdigest()[:20]
        trace_refs.append({"trace_ref": ref, "kind": str(trace.get("kind", ""))[:64],
                           "stage": str(trace.get("stage", ""))[:64],
                           "status": str(trace.get("status", ""))[:24],
                           "error_type": str(trace.get("error_type", "UnknownError"))[:120]})
    return {
        "responsible_component": agent, "responsible_prompt_key": responsible_prompt,
        "workflow_stage": stage,
        "symptom": f"{total} independent tasks reported {category}.",
        "root_cause": cause, "mechanism": mechanism, "confidence": confidence,
        "distinct_task_count": total, "evidence": refs, "workflow_traces": trace_refs,
    }
