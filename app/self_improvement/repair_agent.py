"""Generate isolated prompt candidates; never writes active source files."""

from __future__ import annotations

import json

from ..agent.providers import ChatProvider, LocalPlanningFallback, ProviderUnavailable
from ..redaction import contains_sensitive_value
from .runtime import CONFIG_BOUNDS


MAX_PROMPT_CHARS = 12_000


def generate_prompt_candidate(provider: ChatProvider, *, agent_key: str, current_prompt: str,
                              root_cause: dict) -> dict[str, str]:
    if isinstance(provider, LocalPlanningFallback):
        raise ProviderUnavailable("Internal repair requires a configured generative provider")
    response = provider.complete(
        "You are Forge's internal prompt repair agent. Propose one bounded prompt replacement. "
        "Do not request or include user repository content, secrets, or system configuration. Return JSON only.",
        "Create a candidate improvement grounded in this root-cause report. Return exactly "
        '{"prompt":"complete replacement prompt"}. Do not claim benchmark success.\n'
        + json.dumps({"agent_key": agent_key, "root_cause": root_cause,
                      "current_prompt": current_prompt}, ensure_ascii=True),
    )
    try:
        data = json.loads(response)
    except (TypeError, json.JSONDecodeError):
        raise ProviderUnavailable("Internal repair response was not valid JSON") from None
    candidate = data.get("prompt") if isinstance(data, dict) and set(data) == {"prompt"} else None
    if (not isinstance(candidate, str) or not candidate.strip() or len(candidate) > MAX_PROMPT_CHARS
            or contains_sensitive_value(candidate)):
        raise ProviderUnavailable("Internal repair candidate failed prompt validation")
    return {agent_key: candidate.strip()}


def generate_config_candidate(provider: ChatProvider, *, config_key: str, current_value: int,
                              root_cause: dict) -> dict[str, int]:
    bounds = CONFIG_BOUNDS.get(config_key)
    if bounds is None:
        raise ProviderUnavailable("Internal repair target is not allowlisted")
    if isinstance(provider, LocalPlanningFallback):
        raise ProviderUnavailable("Internal repair requires a configured generative provider")
    response = provider.complete(
        "You are Forge's internal workflow configuration repair agent. Return one bounded integer value as JSON only.",
        "Propose a replacement for this configuration setting using only the supplied evidence. "
        f"The allowed value range is inclusive {bounds[0]} to {bounds[1]}. "
        'Return exactly {"value": integer}.\n'
        + json.dumps({"config_key": config_key, "current_value": current_value,
                      "root_cause": root_cause}, ensure_ascii=True),
    )
    try:
        data = json.loads(response)
    except (TypeError, json.JSONDecodeError):
        raise ProviderUnavailable("Internal configuration repair response was not valid JSON") from None
    value = data.get("value") if isinstance(data, dict) and set(data) == {"value"} else None
    if not isinstance(value, int) or isinstance(value, bool) or not bounds[0] <= value <= bounds[1]:
        raise ProviderUnavailable("Internal configuration candidate failed bounded validation")
    return {config_key: value}
