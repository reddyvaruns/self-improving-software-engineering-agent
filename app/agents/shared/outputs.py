from __future__ import annotations

from typing import Any, TypedDict


class RequirementAnalysisOutput(TypedDict, total=False):
    analysis: str
    provider_available: bool
    _stage_status: str


class PlanningOutput(TypedDict, total=False):
    plan: list[dict[str, str]]
    _stage_status: str


class RepositoryAnalysisOutput(TypedDict, total=False):
    repository_summary: str


class CodeGenerationOutput(TypedDict, total=False):
    candidate_files: dict[str, str]
    no_changes: bool
    no_change_reason: str
    generation_status: str
    generation_error: str
    review: str
    _stage_status: str


class TestingOutput(TypedDict, total=False):
    tests: dict[str, Any]
    candidate_files: dict[str, str]
    _stage_status: str


class CodeReviewOutput(TypedDict, total=False):
    review: str
    review_status: str
    review_findings: list[str]
    needs_approval: bool
    _stage_status: str


class DocumentationOutput(TypedDict, total=False):
    documentation: dict[str, Any]
    _stage_status: str
