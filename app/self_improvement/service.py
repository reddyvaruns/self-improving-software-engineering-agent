"""Orchestrate evidence, RCA, isolated repair, and measured evaluation."""

from __future__ import annotations

from collections import defaultdict
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agent.providers import ChatProvider
from ..models import AgentEvent, AgentIncident, ImprovementProposal
from .benchmarks import compare_benchmarks, evaluate_config, evaluate_prompt
from .evidence import evaluate_evidence
from .repair_agent import generate_config_candidate, generate_prompt_candidate
from .root_cause import analyze_root_cause
from .versions import DEFAULT_SNAPSHOT, ensure_baseline


def incident_evidence(db: Session) -> tuple[list[dict], dict[tuple[str, str, str], list[AgentIncident]]]:
    rows = list(db.scalars(select(AgentIncident).order_by(AgentIncident.created_at.desc()).limit(5000)))
    evidence = []
    groups: dict[tuple[str, str, str], list[AgentIncident]] = defaultdict(list)
    for row in rows:
        details = row.evidence if isinstance(row.evidence, dict) else {}
        status = details.get("status")
        error_type = str(details.get("error_type", "UnknownError"))
        if status not in {"failed", "blocked"}:
            continue
        key = (row.category, row.stage or "workflow", error_type)
        groups[key].append(row)
        ref = sha256(("forge-evidence:" + row.id).encode()).hexdigest()[:20]
        evidence.append({"incident_id": row.id, "evidence_ref": ref, "task_id": row.task_id,
                         "category": row.category, "stage": row.stage, "severity": row.severity,
                         "error_type": error_type, "status": status, "verified": True})
    return evidence, groups


def scan_for_improvement(db: Session, *, created_by: str, provider: ChatProvider,
                         category: str | None = None, stage: str | None = None,
                         error_type: str | None = None) -> tuple[ImprovementProposal | None, list[dict]]:
    evidence_rows, groups = incident_evidence(db)
    evaluated = evaluate_evidence(evidence_rows)
    eligible = [row for row in evaluated if row["eligible"]]
    if category:
        eligible = [row for row in eligible if row["category"] == category]
    if stage:
        eligible = [row for row in eligible if row["stage"] == stage]
    if error_type:
        eligible = [row for row in eligible if row["error_type"] == error_type]
    if not eligible:
        return None, evaluated
    chosen = max(eligible, key=lambda row: (row["impact_score"], row["confidence"], row["independent_task_count"]))
    key = (chosen["category"], chosen["stage"], chosen["error_type"])
    selected = groups[key]
    task_count = len({row.task_id for row in selected})
    # Evidence saved in proposals is redacted and contains opaque references only.
    task_ids = {row.task_id for row in selected}
    persisted_events = list(db.scalars(select(AgentEvent).where(AgentEvent.task_id.in_(task_ids)).order_by(AgentEvent.id)))
    traces = []
    for event in persisted_events:
        payload = event.payload if isinstance(event.payload, dict) else {}
        status = str(payload.get("status", ""))[:24]
        if not (event.kind.endswith("_failed") or event.kind == "error" or status in {"failed", "blocked"}):
            continue
        traces.append({"event_id": event.id, "kind": event.kind,
                       "stage": str(payload.get("stage", ""))[:64], "status": status,
                       "error_type": str(payload.get("error_type", "UnknownError"))[:120]})
    root_cause = analyze_root_cause(selected, traces)
    baseline_version = ensure_baseline(db)
    component = root_cause["responsible_component"]
    prompt_key = f"{component}.system_prompt"
    baseline_snapshot = {**DEFAULT_SNAPSHOT, **baseline_version.snapshot}
    config_key = "workflow.max_corrections" if key[1] == "correct" else None
    if config_key is None and prompt_key not in baseline_snapshot:
        return None, evaluated
    current_prompt = baseline_snapshot.get(prompt_key)
    if config_key is None and not isinstance(current_prompt, str):
        raise ValueError("No supported prompt target exists for the observed component")
    refs = {item["evidence_ref"] for item in evidence_rows
            if item["category"] == key[0] and item["stage"] == key[1] and item["error_type"] == key[2]}
    safe_evidence = {**chosen, "evidence_refs": sorted(refs), "distinct_task_count": task_count}
    proposal = ImprovementProposal(status="detected", category=chosen["category"],
                                   root_cause={}, evidence=safe_evidence,
                                   candidate_changes={}, baseline_version_id=baseline_version.id,
                                   candidate_version_id=None, benchmark={}, comparison={},
                                   created_by=created_by)
    db.add(proposal)
    db.commit()
    db.refresh(proposal)
    try:
        proposal.status = "evaluating"
        db.commit()
        proposal.root_cause = root_cause
        if config_key:
            current_config = baseline_snapshot[config_key]
            candidate = generate_config_candidate(provider, config_key=config_key,
                                                  current_value=current_config, root_cause=root_cause)
            target_key = config_key
        else:
            candidate = generate_prompt_candidate(provider, agent_key=prompt_key,
                                                  current_prompt=current_prompt, root_cause=root_cause)
            target_key = prompt_key
        proposal.candidate_changes = candidate
        db.commit()
        if config_key:
            baseline_metrics = evaluate_config(config_key, current_config)
            candidate_metrics = evaluate_config(config_key, candidate[target_key])
        else:
            baseline_metrics = evaluate_prompt(provider, current_prompt, prompt_key)
            candidate_metrics = evaluate_prompt(provider, candidate[target_key], prompt_key)
        comparison = compare_benchmarks(baseline_metrics, candidate_metrics)
        proposal.comparison = comparison
        candidate_metrics["mandatory_checks_passed"] = comparison["mandatory_checks_passed"]
        proposal.benchmark = candidate_metrics
        proposal.status = "proposed" if comparison["mandatory_checks_passed"] else "failed"
        db.commit()
        if comparison["deployable"]:
            proposal.status = "awaiting_approval"
        db.commit()
        db.refresh(proposal)
    except Exception as exc:
        db.rollback()
        proposal = db.get(ImprovementProposal, proposal.id)
        if proposal is not None:
            proposal.status = "failed"
            proposal.comparison = {"failure_type": type(exc).__name__,
                                   "detail": "Candidate generation or benchmark evaluation was unavailable."}
            db.commit()
        raise
    return proposal, evaluated
