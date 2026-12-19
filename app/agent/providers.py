"""Chat model adapters and an explicit, non-generative local fallback."""

from __future__ import annotations

import json
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Protocol
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from ..config import settings


class ChatProvider(Protocol):
    name: str
    def complete(self, system: str, prompt: str) -> str: ...


class ProviderUnavailable(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


def _retry_delay(exc: HTTPError | None, attempt: int, *, max_delay: float = 30.0) -> float:
    """Compute bounded retry delay, honoring Retry-After when present."""
    if exc is not None and getattr(exc, "headers", None):
        raw = exc.headers.get("Retry-After")
        if isinstance(raw, str) and raw.strip():
            text = raw.strip()
            try:
                return max(0.0, min(max_delay, float(text)))
            except ValueError:
                try:
                    target = parsedate_to_datetime(text)
                    if target.tzinfo is None:
                        target = target.replace(tzinfo=timezone.utc)
                    delta = (target - datetime.now(timezone.utc)).total_seconds()
                    return max(0.0, min(max_delay, delta))
                except (TypeError, ValueError):
                    pass
    base = min(8.0, 0.5 * (2 ** attempt))
    return min(max_delay, base + random.uniform(0.0, 0.25 * base))


class GroqChatProvider:
    name = "groq"

    def __init__(self, api_key: str, model: str, timeout: int = 45, *, max_retries: int = 2, sleep=time.sleep):
        self._key, self._model, self._timeout = api_key, model, timeout
        self._max_retries, self._sleep = max(0, min(max_retries, 3)), sleep
        self.last_usage: dict | None = None

    def complete(self, system: str, prompt: str) -> str:
        self.last_usage = None
        if not self._key or not self._model:
            raise ProviderUnavailable("Groq provider is not configured")
        payload = json.dumps({"model": self._model, "temperature": 0.2, "messages": [
            {"role": "system", "content": system}, {"role": "user", "content": prompt},
        ]}).encode()
        request = Request("https://api.groq.com/openai/v1/chat/completions", data=payload, method="POST", headers={
            "Authorization": "Bearer " + self._key, "Content-Type": "application/json", "User-Agent": "forge-engineering-agent/0.1",
        })
        operation = system.split(".", 1)[0][:80]
        from .observability import record_model_call
        transient_statuses = {408, 429, 500, 502, 503, 504}
        attempts = self._max_retries + 1
        deadline = time.monotonic() + max(float(self._timeout), 5.0)
        for attempt in range(attempts):
            started = time.monotonic()
            try:
                with urlopen(request, timeout=self._timeout) as response:
                    raw = response.read()
                data = json.loads(raw)
                choices = data.get("choices") if isinstance(data, dict) else None
                if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                    raise ProviderUnavailable("Groq response did not contain a completion")
                choice = choices[0]
                message = choice.get("message")
                result = message.get("content") if isinstance(message, dict) else None
                if not isinstance(result, str) or not result.strip():
                    raise ProviderUnavailable("Groq returned an empty completion")
                raw_usage = data.get("usage") if isinstance(data, dict) else None
                raw_usage = raw_usage if isinstance(raw_usage, dict) else {}
                def nonnegative_int(name: str):
                    value = raw_usage.get(name)
                    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
                raw_cost = raw_usage.get("cost", raw_usage.get("cost_usd"))
                cost_usd = float(raw_cost) if isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool) and raw_cost >= 0 else None
                prompt_tokens, completion_tokens = nonnegative_int("prompt_tokens"), nonnegative_int("completion_tokens")
                total_tokens = nonnegative_int("total_tokens")
                if total_tokens is None and prompt_tokens is not None and completion_tokens is not None:
                    total_tokens = prompt_tokens + completion_tokens
                self.last_usage = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                                   "total_tokens": total_tokens, "cost_usd": cost_usd}
                if choice.get("finish_reason") == "length":
                    raise ProviderUnavailable("Groq completion was truncated by the model token limit")
                record_model_call(self.name, self._model, operation, True,
                                  int((time.monotonic() - started) * 1000), usage=self.last_usage)
                return result
            except HTTPError as exc:
                retryable = exc.code in transient_statuses
                record_model_call(self.name, self._model, operation, False,
                                  int((time.monotonic() - started) * 1000), f"HTTP_{exc.code}")
                delay = _retry_delay(exc, attempt) if retryable and attempt + 1 < attempts else None
                # Never log the response body: providers may reflect prompt or account data.
                try:
                    exc.close()
                except OSError:
                    pass
                if delay is not None and (time.monotonic() + delay) < deadline:
                    self._sleep(delay)
                    continue
                if exc.code == 429:
                    raise ProviderUnavailable("Groq rate limit exceeded (HTTP 429)",
                                              status_code=429, retryable=True) from None
                raise ProviderUnavailable(f"Groq request failed with HTTP {exc.code}",
                                          status_code=exc.code, retryable=retryable) from None
            except (URLError, TimeoutError, OSError) as exc:
                record_model_call(self.name, self._model, operation, False,
                                  int((time.monotonic() - started) * 1000), type(exc).__name__)
                if attempt + 1 < attempts:
                    delay = _retry_delay(None, attempt)
                    if (time.monotonic() + delay) < deadline:
                        self._sleep(delay)
                        continue
                raise ProviderUnavailable(f"Groq connection failed ({type(exc).__name__})", retryable=True) from None
            except (json.JSONDecodeError, UnicodeDecodeError, KeyError, TypeError) as exc:
                record_model_call(self.name, self._model, operation, False,
                                  int((time.monotonic() - started) * 1000), type(exc).__name__)
                raise ProviderUnavailable("Groq returned a malformed completion response") from None
            except ProviderUnavailable as exc:
                record_model_call(self.name, self._model, operation, False,
                                  int((time.monotonic() - started) * 1000), type(exc).__name__, usage=self.last_usage)
                raise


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
