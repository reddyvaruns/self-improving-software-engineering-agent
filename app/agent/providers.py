"""Chat model adapters and an explicit, non-generative local fallback."""

from __future__ import annotations

import json
import time
from typing import Protocol
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from ..config import settings


class ChatProvider(Protocol):
    name: str
    def complete(self, system: str, prompt: str) -> str: ...


class ProviderUnavailable(RuntimeError):
    pass


class GroqChatProvider:
    name = "groq"

    def __init__(self, api_key: str, model: str, timeout: int = 45):
        self._key, self._model, self._timeout = api_key, model, timeout

    def complete(self, system: str, prompt: str) -> str:
        if not self._key or not self._model:
            raise ProviderUnavailable("Groq provider is not configured")
        payload = json.dumps({"model": self._model, "temperature": 0.2, "messages": [
            {"role": "system", "content": system}, {"role": "user", "content": prompt},
        ]}).encode()
        request = Request("https://api.groq.com/openai/v1/chat/completions", data=payload, method="POST", headers={
            "Authorization": "Bearer " + self._key, "Content-Type": "application/json", "User-Agent": "forge-engineering-agent/0.1",
        })
        started = time.monotonic()
        operation = system.split(".", 1)[0][:80]
        from .observability import record_model_call
        try:
            with urlopen(request, timeout=self._timeout) as response:
                data = json.loads(response.read())
            result = data["choices"][0]["message"]["content"]
            record_model_call(self.name, self._model, operation, True, int((time.monotonic() - started) * 1000))
            return result
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError, IndexError) as exc:
            record_model_call(self.name, self._model, operation, False, int((time.monotonic() - started) * 1000), type(exc).__name__)
            if isinstance(exc, HTTPError):
                print("Groq HTTP status:", exc.code)
                print("Groq response:", exc.read().decode("utf-8", errors="replace"))

            raise ProviderUnavailable(f"Groq request failed ({type(exc).__name__})") from None


class LocalPlanningFallback:
    """Honest offline planner: helps structure a task but never fabricates code."""
    name = "local-planning-fallback"

    def complete(self, system: str, prompt: str) -> str:
        prompt = prompt.strip()
        if "JSON array" in system or "JSON array" in prompt:
            return json.dumps([
                {"step": "Inspect the requested behavior and relevant repository files", "status": "planned"},
                {"step": "Implement the smallest safe change and add regression coverage", "status": "planned"},
                {"step": "Run the project tests in the isolated execution sandbox", "status": "planned"},
            ])
        return "Offline fallback: provider unavailable. No code was generated. Task context retained for manual execution when a model provider is available."


def configured_provider() -> ChatProvider:
    if settings.llm_provider.lower() == "groq" and settings.llm_api_key and settings.llm_model:
        return GroqChatProvider(settings.llm_api_key, settings.llm_model)
    return LocalPlanningFallback()
