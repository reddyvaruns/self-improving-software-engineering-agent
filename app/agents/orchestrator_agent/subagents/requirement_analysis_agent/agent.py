from __future__ import annotations

from .....agent.providers import ChatProvider, LocalPlanningFallback, ProviderUnavailable
from .....redaction import redact_sensitive
from .....agents.shared.outputs import RequirementAnalysisOutput
from .....self_improvement.runtime import active_prompt
from .prompts import SYSTEM_PROMPT


def run(provider: ChatProvider, request: str) -> RequirementAnalysisOutput:
    if isinstance(provider, LocalPlanningFallback):
        return {"analysis": "Generative analysis is unavailable in local planning mode.",
                "provider_available": False, "_stage_status": "blocked"}
    system_prompt = active_prompt("requirement_analysis.system_prompt", SYSTEM_PROMPT)
    bounded_request = redact_sensitive(request)[:12_000]
    try:
        result = provider.complete(system_prompt, bounded_request)
    except ProviderUnavailable as exc:
        if "truncated" not in str(exc).lower():
            raise
        concise_system = (
            f"{system_prompt}\n"
            "Previous response hit the token limit. Keep output ultra-concise: "
            "at most 3 short bulleted risks and 3 short bulleted acceptance criteria, under 120 words."
        )
        result = provider.complete(concise_system, bounded_request[:4_000])
    return {"analysis": result, "provider_available": True}
