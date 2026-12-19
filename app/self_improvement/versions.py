"""Immutable internal Forge agent versions and crash-safe active-version changes."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agents.orchestrator_agent.subagents.code_generation_agent.prompts import SYSTEM_PROMPT as CODEGEN_PROMPT
from ..agents.orchestrator_agent.subagents.code_review_agent.prompts import SYSTEM_PROMPT as REVIEW_PROMPT
from ..agents.orchestrator_agent.subagents.documentation_agent.prompts import SYSTEM_PROMPT as DOCS_PROMPT
from ..agents.orchestrator_agent.subagents.planning_agent.prompts import SYSTEM_PROMPT as PLANNING_PROMPT
from ..agents.orchestrator_agent.subagents.repository_analysis_agent.prompts import ANALYSIS_POLICY
from ..agents.orchestrator_agent.subagents.requirement_analysis_agent.prompts import SYSTEM_PROMPT as REQUIREMENTS_PROMPT
from ..agents.orchestrator_agent.subagents.testing_agent.prompts import SYSTEM_PROMPT as TESTING_PROMPT
from ..models import AgentRuntimeState, AgentVersion, ImprovementDeployment, ImprovementProposal
from ..config import settings


DEFAULT_SNAPSHOT = {
    "requirement_analysis.system_prompt": REQUIREMENTS_PROMPT,
    "repository_analysis.analysis_policy": ANALYSIS_POLICY,
    "planning.system_prompt": PLANNING_PROMPT,
    "code_generation.system_prompt": CODEGEN_PROMPT,
    "testing.system_prompt": TESTING_PROMPT,
    "code_review.system_prompt": REVIEW_PROMPT,
    "documentation.system_prompt": DOCS_PROMPT,
    "workflow.max_corrections": settings.agent_max_corrections,
    "tool.sandbox_timeout_seconds": settings.sandbox_timeout,
}


def snapshot_hash(snapshot: dict) -> str:
    encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def ensure_baseline(db: Session) -> AgentVersion:
    state = db.get(AgentRuntimeState, "primary")
    if state and state.active_version_id:
        active = db.get(AgentVersion, state.active_version_id)
        if active:
            return active
    baseline_hash = snapshot_hash(DEFAULT_SNAPSHOT)
    baseline = db.scalar(select(AgentVersion).where(AgentVersion.snapshot_sha256 == baseline_hash))
    if baseline is None:
        maximum = db.scalar(select(func.max(AgentVersion.version_number))) or 0
        baseline = AgentVersion(version_number=maximum + 1, proposal_id=None,
                                snapshot=dict(DEFAULT_SNAPSHOT), snapshot_sha256=baseline_hash)
        db.add(baseline)
        db.flush()
    if state is None:
        state = AgentRuntimeState(id="primary", active_version_id=baseline.id, revision=0)
        db.add(state)
    else:
        state.active_version_id = baseline.id
        state.revision += 1
    db.flush()
    return baseline


def recover_interrupted_deployments(db: Session) -> int:
    rows = list(db.scalars(select(ImprovementDeployment).where(ImprovementDeployment.state == "deploying")
                           .with_for_update()))
    if not rows:
        return 0
    state = db.get(AgentRuntimeState, "primary")
    recovered = 0
    for deployment in rows:
        if state and state.active_version_id == deployment.target_version_id:
            deployment.state = "deployed"
            proposal = db.get(ImprovementProposal, deployment.proposal_id)
            if proposal:
                proposal.status = "deployed"
        else:
            if state:
                state.active_version_id = deployment.previous_version_id
                state.revision += 1
            deployment.state = "rolled_back"
            deployment.error = "Recovered interrupted activation; previous active version restored."
            proposal = db.get(ImprovementProposal, deployment.proposal_id)
            if proposal:
                proposal.status = "rolled_back"
        deployment.finished_at = datetime.now(timezone.utc)
        recovered += 1
    db.flush()
    return recovered


def activate_approved_version(db: Session, proposal: ImprovementProposal, *, user_id: str) -> ImprovementDeployment:
    if proposal.status != "approved" or proposal.reviewer_decision != "approved" or not proposal.candidate_version_id:
        raise ValueError("Only a human-approved proposal with an immutable version can be deployed")
    if not proposal.benchmark or not proposal.benchmark.get("mandatory_checks_passed"):
        raise ValueError("Mandatory regression benchmarks did not pass")
    version = db.get(AgentVersion, proposal.candidate_version_id)
    if version is None or version.proposal_id != proposal.id:
        raise ValueError("Proposal version reference is invalid")
    state = db.scalar(select(AgentRuntimeState).where(AgentRuntimeState.id == "primary").with_for_update())
    if state is None:
        raise ValueError("Active Forge version state has not been initialized")
    deployment = ImprovementDeployment(proposal_id=proposal.id, target_version_id=version.id,
                                       previous_version_id=state.active_version_id, state="deploying",
                                       initiated_by=user_id)
    db.add(deployment)
    db.commit()  # Durable intent lets startup recovery handle a process interruption.
    db.refresh(deployment)
    try:
        state = db.scalar(select(AgentRuntimeState).where(AgentRuntimeState.id == "primary").with_for_update())
        if state is None or state.active_version_id != deployment.previous_version_id:
            deployment.state = "rolled_back"
            deployment.error = "Active version changed during deployment; candidate was not activated."
            deployment.finished_at = datetime.now(timezone.utc)
            db.commit()
            raise ValueError("Active version changed during deployment; retry against the current baseline")
        state.active_version_id = version.id
        state.revision += 1
        deployment.state = "deployed"
        deployment.finished_at = datetime.now(timezone.utc)
        proposal.status = "deployed"
        db.commit()
    except ValueError:
        raise
    except Exception:
        db.rollback()
        raise
    return deployment


def rollback_deployment(db: Session, deployment: ImprovementDeployment, *, user_id: str) -> ImprovementDeployment:
    if deployment.state != "deployed" or deployment.previous_version_id is None:
        raise ValueError("Deployment has no prior version to restore")
    state = db.get(AgentRuntimeState, "primary")
    if state is None or state.active_version_id != deployment.target_version_id:
        raise ValueError("Deployment is not the active version; refusing to overwrite newer state")
    proposal = db.get(ImprovementProposal, deployment.proposal_id)
    rollback = ImprovementDeployment(proposal_id=deployment.proposal_id,
                                     target_version_id=deployment.previous_version_id,
                                     previous_version_id=state.active_version_id, state="rolled_back",
                                     initiated_by=user_id, finished_at=datetime.now(timezone.utc))
    db.add(rollback)
    state.active_version_id = deployment.previous_version_id
    state.revision += 1
    deployment.state = "rolled_back"
    if proposal:
        proposal.status = "rolled_back"
    db.flush()
    return rollback
