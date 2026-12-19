from __future__ import annotations

from .....agent.providers import ChatProvider, LocalPlanningFallback, ProviderUnavailable
from .....agents.shared.output_validation import parse_generation
from .....agents.shared.outputs import CodeGenerationOutput
from .....redaction import redact_sensitive
from .....self_improvement.runtime import active_prompt
from .prompts import RESPONSE_SCHEMA, SYSTEM_PROMPT


def run(provider: ChatProvider, request: str, repository_summary: str,
        provider_available: bool) -> CodeGenerationOutput:
    if isinstance(provider, LocalPlanningFallback) or not provider_available:
        return {"candidate_files": {}, "generation_status": "blocked",
                "generation_error": "No code-generating provider is configured.", "_stage_status": "blocked"}
    prompt = ("Return only one valid JSON object and no prose. " + RESPONSE_SCHEMA
              + " Escape newlines inside JSON strings. Task: "
              + redact_sensitive(request) + "\nRepository:\n" + redact_sensitive(repository_summary[:20_000]))
    for attempt in range(2):
        try:
            raw = provider.complete(active_prompt("code_generation.system_prompt", SYSTEM_PROMPT), prompt)
            files, no_changes, reason = parse_generation(raw)
            return {"candidate_files": files, "no_changes": no_changes, "no_change_reason": reason,
                    "generation_status": "no_changes" if no_changes else "generated",
                    "review": "Generated candidate files are awaiting isolated tests.",
                    "_stage_status": "no_changes" if no_changes else "completed"}
        except ProviderUnavailable:
            raise
        except (ValueError, TypeError):
            if attempt == 0:
                prompt += "\nYour previous response did not match the required schema. Return a complete valid JSON object using exactly one schema above."
                continue
            raise ProviderUnavailable("Code generation failed JSON/schema/path validation after one correction attempt") from None
    raise ProviderUnavailable("Code generation ended without a validated response")
