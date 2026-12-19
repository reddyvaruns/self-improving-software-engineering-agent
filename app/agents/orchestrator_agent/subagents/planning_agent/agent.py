from __future__ import annotations

from .....agent.providers import ChatProvider, LocalPlanningFallback, ProviderUnavailable
from .....agents.shared.output_validation import parse_json
from .....agents.shared.outputs import PlanningOutput
from .....redaction import redact_sensitive
from .....self_improvement.runtime import active_prompt
from .prompts import SYSTEM_PROMPT


def run(provider: ChatProvider, request: str, analysis: str, provider_available: bool) -> PlanningOutput:
    if not provider_available:
        fallback = LocalPlanningFallback().complete("JSON array", request)
        parsed = parse_json(fallback)
        steps = parsed if isinstance(parsed, list) else []
        return {"plan": [{"step": str(x.get("step", x))[:500], "status": "planned"} for x in steps[:20]],
                "_stage_status": "blocked"}
    try:
        raw = provider.complete(
            active_prompt("planning.system_prompt", SYSTEM_PROMPT),
            redact_sensitive(request + "\n\nAnalysis:\n" + analysis),
        )
        parsed = parse_json(raw)
        if not isinstance(parsed, list) or not parsed:
            raise ValueError("Planning response must be a non-empty JSON array")
    except (ValueError, TypeError) as exc:
        raise ProviderUnavailable("Groq returned an invalid planning response") from exc
    normalized: list[dict[str, str]] = []
    for item in parsed[:20]:
        step = item.get("step") if isinstance(item, dict) else item
        if isinstance(step, str) and step.strip():
            normalized.append({"step": step.strip()[:500], "status": "planned"})
    if not normalized:
        raise ProviderUnavailable("Groq returned no usable planning steps")
    return {"plan": normalized}
