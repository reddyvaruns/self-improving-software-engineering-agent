"""Authenticated API for the isolated Forge internal improvement workspace."""

from __future__ import annotations

import hashlib
import os
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..agent.providers import ProviderUnavailable, configured_provider
from ..api.deps import current_user
from ..db import get_db
from ..models import (AgentIncident, AgentRuntimeState, AgentVersion,
                      ImprovementDeployment, ImprovementProposal, User)
from ..redaction import redact_sensitive
from .evidence import evaluate_evidence
from .engineering_benchmarks import TASKS, compare_paired_replays, replay_engineering_suite
from .service import incident_evidence, scan_for_improvement
from .versions import (activate_approved_version, ensure_baseline, rollback_deployment,
                       snapshot_hash)


router = APIRouter()


def _is_approver(user: User) -> bool:
    allowed = {value.strip().lower() for value in os.environ.get("FORGE_IMPROVEMENT_APPROVER_IDS", "").split(",") if value.strip()}
    return user.id.lower() in allowed or user.email.lower() in allowed


def _require_approver(user: User) -> None:
    allowed = os.environ.get("FORGE_IMPROVEMENT_APPROVER_IDS", "").strip()
    if not allowed:
        raise HTTPException(503, "Internal improvement approval is disabled until FORGE_IMPROVEMENT_APPROVER_IDS is configured")
    if not _is_approver(user):
        raise HTTPException(403, "This account is not authorized to approve Forge internal improvements")


def _version_view(version: AgentVersion | None, active_id: str | None) -> dict | None:
    if version is None:
        return None
    return {"id": version.id, "version_number": version.version_number,
            "snapshot_sha256": version.snapshot_sha256, "proposal_id": version.proposal_id,
            "active": version.id == active_id, "created_at": version.created_at.isoformat()}


def _proposal_view(proposal: ImprovementProposal, versions: dict[str, AgentVersion]) -> dict:
    changes = proposal.candidate_changes if isinstance(proposal.candidate_changes, dict) else {}
    # Never serialize candidate prompt/config contents, source code, or provider prompts.
    manifest = [{"key": key, "sha256": hashlib.sha256(value.encode()).hexdigest()}
                for key, value in sorted(changes.items()) if isinstance(value, str)]
    candidate_version = versions.get(proposal.candidate_version_id or "")
    baseline_version = versions.get(proposal.baseline_version_id or "")
    return {"id": proposal.id, "status": proposal.status, "category": proposal.category,
            "root_cause": proposal.root_cause, "evidence": proposal.evidence,
            "candidate_manifest": manifest, "benchmark": proposal.benchmark,
            "comparison": proposal.comparison,
            "baseline_version": _version_view(baseline_version, None),
            "candidate_version": _version_view(candidate_version, None),
            "reviewer_decision": proposal.reviewer_decision,
            "reviewer_note": proposal.reviewer_note, "created_at": proposal.created_at.isoformat(),
            "updated_at": proposal.updated_at.isoformat()}


def _all_proposals(db: Session) -> tuple[list[ImprovementProposal], dict[str, AgentVersion]]:
    proposals = list(db.scalars(select(ImprovementProposal).order_by(ImprovementProposal.created_at.desc()).limit(100)))
    ids = {value for proposal in proposals for value in (proposal.baseline_version_id, proposal.candidate_version_id) if value}
    versions = {row.id: row for row in db.scalars(select(AgentVersion).where(AgentVersion.id.in_(ids)))} if ids else {}
    return proposals, versions


@router.get("/improvements/overview")
def improvement_overview(db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        ensure_baseline(db)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(503, f"Internal improvement storage is unavailable ({type(exc).__name__})") from None
    evidence, _ = incident_evidence(db)
    evaluated = evaluate_evidence(evidence)
    proposals, versions = _all_proposals(db)
    state = db.get(AgentRuntimeState, "primary")
    active = db.get(AgentVersion, state.active_version_id) if state and state.active_version_id else None
    counts = dict(db.execute(select(ImprovementProposal.status, func.count()).group_by(ImprovementProposal.status)).all())
    safe_incidents = [{key: item[key] for key in ("evidence_ref", "category", "stage", "severity", "error_type", "status")}
                      for item in evidence[-200:]]
    return {"can_approve": _is_approver(user),
            "approval_configured": bool(os.environ.get("FORGE_IMPROVEMENT_APPROVER_IDS", "").strip()),
            "incident_count": len(evidence), "patterns": evaluated, "incidents": safe_incidents,
            "proposal_counts": counts, "proposals": [_proposal_view(item, versions) for item in proposals],
            "active_version": _version_view(active, active.id if active else None),
            "versions": [_version_view(item, active.id if active else None) for item in
                         db.scalars(select(AgentVersion).order_by(AgentVersion.version_number.desc()).limit(50))],
            "deployments": deployment_history(db)}


@router.get("/improvements/incidents")
def improvement_incidents(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    evidence, _ = incident_evidence(db)
    return [{key: item[key] for key in ("evidence_ref", "category", "stage", "severity", "error_type", "status")}
            for item in evidence[-500:]]


@router.get("/improvements/proposals")
def improvement_proposals(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    proposals, versions = _all_proposals(db)
    return [_proposal_view(item, versions) for item in proposals]


@router.post("/improvements/scan", status_code=201)
def scan(body: dict | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_approver(user)
    filters = body or {}
    try:
        proposal, evaluated = scan_for_improvement(
            db, created_by=user.id, provider=configured_provider(),
            category=filters.get("category"), stage=filters.get("stage"), error_type=filters.get("error_type"))
    except (ProviderUnavailable, ValueError) as exc:
        raise HTTPException(503, str(exc)) from None
    if proposal is None:
        return {"proposal": None, "patterns": evaluated,
                "message": "No recurring, sufficiently confident and repairable failure pattern is eligible."}
    return {"proposal": _proposal_view(proposal, {}), "patterns": evaluated}


@router.post("/improvements/proposals/{proposal_id}/decision")
def proposal_decision(proposal_id: str, body: dict, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_approver(user)
    decision = body.get("decision")
    note = redact_sensitive(str(body.get("note", "")))[:1000]
    if decision not in {"approved", "rejected"}:
        raise HTTPException(422, "decision must be approved or rejected")
    proposal = db.get(ImprovementProposal, proposal_id)
    if proposal is None:
        raise HTTPException(404, "Improvement proposal not found")
    if proposal.status != "awaiting_approval" or proposal.reviewer_decision != "pending":
        raise HTTPException(409, "Proposal is not awaiting a human decision")
    proposal.reviewed_by = user.id
    proposal.reviewer_decision = decision
    proposal.reviewer_note = note
    if decision == "rejected":
        proposal.status = "rejected"
        db.commit()
        return {"id": proposal.id, "status": proposal.status}
    if not proposal.benchmark or not proposal.benchmark.get("mandatory_checks_passed") \
            or not proposal.comparison or not proposal.comparison.get("deployable"):
        raise HTTPException(409, "Mandatory benchmark checks did not pass; proposal cannot be approved")
    baseline = db.get(AgentVersion, proposal.baseline_version_id) if proposal.baseline_version_id else None
    if baseline is None:
        raise HTTPException(409, "Proposal baseline version is unavailable")
    changes = proposal.candidate_changes if isinstance(proposal.candidate_changes, dict) else {}
    snapshot = {**baseline.snapshot, **changes}
    version = AgentVersion(version_number=(db.scalar(select(func.max(AgentVersion.version_number))) or 0) + 1,
                           proposal_id=proposal.id, snapshot=snapshot, snapshot_sha256=snapshot_hash(snapshot),
                           approved_by=user.id)
    db.add(version)
    try:
        db.flush()
        proposal.candidate_version_id = version.id
        proposal.status = "approved"
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An identical or concurrent immutable version already exists") from None
    return {"id": proposal.id, "status": proposal.status,
            "candidate_version": _version_view(version, None)}


@router.post("/improvements/proposals/{proposal_id}/benchmark-replay")
def benchmark_replay(proposal_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Run the same bounded engineering task set with baseline and candidate prompts."""
    _require_approver(user)
    proposal = db.get(ImprovementProposal, proposal_id)
    if proposal is None:
        raise HTTPException(404, "Improvement proposal not found")
    if proposal.status not in {"proposed", "awaiting_approval"} or proposal.reviewer_decision != "pending":
        raise HTTPException(409, "Only an undecided proposal can be benchmarked")
    baseline = db.get(AgentVersion, proposal.baseline_version_id) if proposal.baseline_version_id else None
    changes = proposal.candidate_changes if isinstance(proposal.candidate_changes, dict) else {}
    prompt_keys = [key for key, value in changes.items()
                   if key.endswith(".system_prompt") and isinstance(value, str)]
    if baseline is None or len(prompt_keys) != 1:
        raise HTTPException(409, "Paired engineering replay currently supports one specialist prompt candidate")
    target = prompt_keys[0]
    if target not in {task["agent_key"] for task in TASKS}:
        raise HTTPException(409, "This prompt target does not have a task in the engineering replay dataset")
    candidate_snapshot = {**baseline.snapshot, **changes}
    try:
        provider = configured_provider()
        baseline_metrics = replay_engineering_suite(provider, baseline.snapshot)
        candidate_metrics = replay_engineering_suite(provider, candidate_snapshot)
    except ProviderUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    comparison = compare_paired_replays(baseline_metrics, candidate_metrics)
    replay_config = {"provider": getattr(provider, "name", type(provider).__name__),
                     "baseline_version_id": baseline.id,
                     "candidate_snapshot_sha256": snapshot_hash(candidate_snapshot),
                     "changed_prompt_target": target,
                     "scoring_config": "engineering-contract-scoring-v1"}
    baseline_metrics["configuration"] = replay_config
    candidate_metrics["configuration"] = replay_config
    proposal.benchmark = candidate_metrics | {"mandatory_checks_passed": comparison["mandatory_checks_passed"]}
    proposal.comparison = comparison
    proposal.status = "awaiting_approval" if comparison["deployable"] else "proposed"
    db.commit()
    return {"id": proposal.id, "status": proposal.status,
            "benchmark": proposal.benchmark, "comparison": proposal.comparison}


@router.post("/improvements/proposals/{proposal_id}/deploy")
def deploy_proposal(proposal_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_approver(user)
    proposal = db.get(ImprovementProposal, proposal_id)
    if proposal is None:
        raise HTTPException(404, "Improvement proposal not found")
    try:
        deployment = activate_approved_version(db, proposal, user_id=user.id)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from None
    return {"id": deployment.id, "proposal_id": proposal.id, "state": deployment.state}


@router.post("/improvements/deployments/{deployment_id}/rollback")
def rollback(deployment_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _require_approver(user)
    deployment = db.get(ImprovementDeployment, deployment_id)
    if deployment is None:
        raise HTTPException(404, "Improvement deployment not found")
    try:
        result = rollback_deployment(db, deployment, user_id=user.id)
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from None
    return {"id": result.id, "state": result.state,
            "active_version_id": result.target_version_id}


@router.get("/improvements/versions")
def versions(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    try:
        ensure_baseline(db)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(503, f"Internal improvement storage is unavailable ({type(exc).__name__})") from None
    state = db.get(AgentRuntimeState, "primary")
    active_id = state.active_version_id if state else None
    return [_version_view(row, active_id) for row in
            db.scalars(select(AgentVersion).order_by(AgentVersion.version_number.desc()).limit(100))]


def deployment_history(db: Session) -> list[dict]:
    rows = list(db.scalars(select(ImprovementDeployment).order_by(ImprovementDeployment.started_at.desc()).limit(100)))
    return [{"id": row.id, "proposal_id": row.proposal_id, "target_version_id": row.target_version_id,
             "previous_version_id": row.previous_version_id, "state": row.state, "error": row.error,
             "started_at": row.started_at.isoformat(),
             "finished_at": row.finished_at.isoformat() if row.finished_at else None} for row in rows]


@router.get("/improvements/deployments")
def improvement_deployments(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return deployment_history(db)
