"""Conservative recurrence checks that count independent tasks, not retries."""

from collections import defaultdict
from typing import Iterable


SEVERITY_IMPACT = {"critical": 1.0, "high": 0.8, "medium": 0.5, "low": 0.2, "info": 0.0}


def recurring_patterns(incidents: Iterable[dict], *, minimum_tasks: int = 2) -> list[dict]:
    grouped: dict[tuple[str, str], set[str]] = defaultdict(set)
    for item in incidents:
        task_id = str(item.get("task_id", ""))
        category = str(item.get("category", ""))
        user_id = str(item.get("user_id", ""))
        if task_id and category and user_id:
            grouped[(user_id, category)].add(task_id)
    return [{"user_id": user_id, "category": category, "independent_task_count": len(tasks),
             "eligible_for_review": len(tasks) >= minimum_tasks}
            for (user_id, category), tasks in sorted(grouped.items())]


def evaluate_evidence(incidents: Iterable[dict], *, minimum_tasks: int = 3,
                      minimum_confidence: float = 0.75) -> list[dict]:
    """Score only persisted failed/blocked incidents, deduplicated by task.

    Confidence grows with independent tasks and severity. Retries do not count as
    independent evidence. Raw prompts, repository contents and user identifiers
    are intentionally excluded from the returned aggregates.
    """
    grouped: dict[tuple[str, str, str], dict[str, dict]] = defaultdict(dict)
    for item in incidents:
        if item.get("status") not in {"failed", "blocked"} or not item.get("verified", True):
            continue
        task_id = str(item.get("task_id", ""))
        category = str(item.get("category", ""))
        stage = str(item.get("stage", "workflow"))[:64]
        error_type = str(item.get("error_type", "UnknownError"))[:120]
        if task_id and category:
            grouped[(category, stage, error_type)].setdefault(task_id, item)
    evaluated = []
    for (category, stage, error_type), task_map in sorted(grouped.items()):
        records = list(task_map.values())
        count = len(records)
        severity = max((str(row.get("severity", "medium")).lower() for row in records),
                       key=lambda value: SEVERITY_IMPACT.get(value, 0.5))
        impact = round(SEVERITY_IMPACT.get(severity, 0.5), 3)
        independent_factor = min(1.0, count / max(minimum_tasks, 1))
        confidence = round(min(0.99, 0.55 + 0.15 * max(0, count - 1) + 0.15 * impact), 3)
        eligible = count >= minimum_tasks and confidence >= minimum_confidence and impact > 0
        evaluated.append({
            "category": category, "stage": stage, "error_type": error_type,
            "independent_task_count": count,
            "severity": severity, "impact_score": impact,
            "confidence": confidence, "evidence_score": round(independent_factor * impact, 3),
            "eligible": eligible,
            "evidence_refs": sorted({str(row.get("evidence_ref") or row.get("incident_id") or "")
                                     for row in records if row.get("evidence_ref") or row.get("incident_id")}),
        })
    return evaluated
