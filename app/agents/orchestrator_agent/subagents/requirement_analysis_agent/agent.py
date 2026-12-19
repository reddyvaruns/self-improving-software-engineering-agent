from __future__ import annotations

from .....agent.providers import ChatProvider, LocalPlanningFallback
from .....redaction import redact_sensitive
from .....agents.shared.outputs import RequirementAnalysisOutput
from .prompts import SYSTEM_PROMPT


def run(provider: ChatProvider, request: str) -> RequirementAnalysisOutput:
    if isinstance(provider, LocalPlanningFallback):
        return {"analysis": "Generative analysis is unavailable in local planning mode.",
                "provider_available": False, "_stage_status": "blocked"}
    result = provider.complete(
        SYSTEM_PROMPT,
        redact_sensitive(request),
    )
    return {"analysis": result, "provider_available": True}
