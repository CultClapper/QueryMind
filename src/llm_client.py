"""Provider-independent LLM client.

The HTTP client uses a configured OpenAI-compatible
``/chat/completions`` endpoint. The default fake client supports tests
and keyless demos.
"""

from __future__ import annotations

import json
import math
import re
import time
import urllib.error
import urllib.request
from http.client import HTTPException
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from typing import Literal

from pydantic import BaseModel

from .config import Settings, settings


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_PROVIDER_HTTP = urllib.request.build_opener(_NoRedirects())
_MAX_RESPONSE_BYTES = 1024 * 1024


ProviderMode = Literal["auto", "groq", "gemini", "fake"]
_RETRYABLE = {"network", "timeout", "unavailable"}
_PUBLIC_ERRORS = {
    "configuration": "Model provider is not configured",
    "authentication": "Model provider authentication failed",
    "quota": "Model provider rate limit or quota reached",
    "timeout": "Model provider timed out",
    "network": "Could not reach the model provider",
    "unavailable": "Model provider is temporarily unavailable",
    "response": "Model provider returned an invalid response",
}


class LLMUsage(BaseModel):
    """Token usage reported by the provider (fields may be unknown)."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class ProviderCall(BaseModel):
    """Safe metrics for one provider call, including any transport retry."""

    provider: str
    model: str
    latency_ms: float
    http_attempts: int = 0
    usage: LLMUsage = LLMUsage()
    error_code: str | None = None


class LLMError(RuntimeError):
    """Provider failure with safe classification and request-local metrics."""

    def __init__(self, message: str, *, code: str = "request") -> None:
        super().__init__(message)
        self.code = code
        self.provider_calls: tuple[ProviderCall, ...] = ()
        self.fallback_used = False

    @property
    def public_message(self) -> str:
        return _PUBLIC_ERRORS.get(self.code, "Model request failed")


class LLMCompletion(BaseModel):
    """A completed LLM response."""

    text: str
    model: str
    usage: LLMUsage = LLMUsage()
    provider_calls: tuple[ProviderCall, ...] = ()
    fallback_used: bool = False


class LLMClient(ABC):
    """Provider-independent LLM abstraction."""

    def __init__(self, provider: str, model: str) -> None:
        self.provider = provider
        self.model = model

    def for_request(self) -> LLMClient:
        return self

    @abstractmethod
    def complete(self, prompt: str) -> LLMCompletion:
        """Complete a prompt and return the model's text response."""


class OpenAICompatibleClient(LLMClient):
    """Client for any OpenAI-compatible ``/chat/completions`` endpoint."""

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 60.0,
        *,
        provider: str = "openai_compatible",
        retries: int = 0,
    ) -> None:
        super().__init__(provider=provider, model=model.strip())
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = min(1, max(0, retries))

    def _safe_model(self, value: object) -> str:
        if (
            isinstance(value, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,127}", value)
            and (not self.api_key or self.api_key not in value)
        ):
            return value
        return ""

    def complete(self, prompt: str) -> LLMCompletion:
        start = time.perf_counter()
        http_attempts = 0
        configured_model = self._safe_model(self.model)

        def metrics(model: str, usage: LLMUsage, error: str | None = None) -> ProviderCall:
            return ProviderCall(
                provider=self.provider,
                model=model,
                latency_ms=(time.perf_counter() - start) * 1000,
                http_attempts=http_attempts,
                usage=usage,
                error_code=error,
            )

        try:
            if not self.api_key:
                raise LLMError("No LLM API key configured", code="configuration")
            if not configured_model:
                raise LLMError("No valid LLM model configured", code="configuration")
            if not self.base_url or not math.isfinite(self.timeout) or self.timeout <= 0:
                raise LLMError("Invalid LLM endpoint or timeout", code="configuration")

            body = {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
            }
            if self.provider == "groq":
                body["max_completion_tokens"] = 2048
            if self.provider == "groq" and self.model.startswith("openai/gpt-oss-"):
                body.update(reasoning_effort="low", include_reasoning=False)
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"}
            if self.provider == "groq":
                headers["User-Agent"] = "QueryMind/0.1.0"
            request = urllib.request.Request(
                f"{self.base_url}/chat/completions",
                data=json.dumps(body).encode(),
                headers=headers,
                method="POST",
            )
            while True:
                http_attempts += 1
                try:
                    completion = self._send(request)
                    break
                except LLMError as exc:
                    if exc.code not in _RETRYABLE or http_attempts > self.retries:
                        raise
                    time.sleep(0.15)
        except (LLMError, ValueError) as exc:
            error = exc if isinstance(exc, LLMError) else LLMError("Invalid LLM request", code="configuration")
            error.provider_calls = (metrics(configured_model, LLMUsage(), error.code),)
            raise error from None

        return completion.model_copy(update={
            "provider_calls": (metrics(completion.model, completion.usage),),
        })

    def _send(self, request: urllib.request.Request) -> LLMCompletion:
        try:
            with _PROVIDER_HTTP.open(request, timeout=self.timeout) as response:
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise LLMError("LLM response exceeded the size limit", code="response")
            payload = json.loads(raw)
            text = payload["choices"][0]["message"]["content"]
            if not isinstance(text, str) or not text.strip() or self.api_key in text:
                raise TypeError
            usage = payload.get("usage") or {}
            tokens = {
                key: value
                for key in ("prompt_tokens", "completion_tokens")
                if type(value := usage.get(key)) is int and 0 <= value <= 2**31 - 1
            }
            model = self._safe_model(payload.get("model")) or self.model
        except urllib.error.HTTPError as exc:
            exc.close()
            status = exc.code
            code = {401: "authentication", 403: "authentication", 408: "timeout", 429: "quota"}.get(status)
            raise LLMError(
                f"LLM request failed (HTTP {status})",
                code=code or ("unavailable" if 500 <= status <= 599 else "request"),
            ) from None
        except urllib.error.URLError as exc:
            code = "timeout" if isinstance(exc.reason, TimeoutError) else "network"
            raise LLMError("Could not reach the LLM provider", code=code) from None
        except TimeoutError:
            raise LLMError("LLM request timed out", code="timeout") from None
        except (OSError, HTTPException):
            raise LLMError("Could not reach the LLM provider", code="network") from None
        except (AttributeError, KeyError, IndexError, TypeError, ValueError, RecursionError):
            raise LLMError("Unexpected LLM response", code="response") from None
        return LLMCompletion(text=text, model=model, usage=LLMUsage(**tokens))


class AutoLLMClient(LLMClient):
    """Try Groq first and keep an eligible fallback local to one request."""

    def __init__(self, groq: LLMClient, gemini: LLMClient) -> None:
        super().__init__("auto", "")
        self.groq = groq
        self.gemini = gemini

    def for_request(self) -> LLMClient:
        return _AutoRequest(self.groq, self.gemini)

    def complete(self, prompt: str) -> LLMCompletion:
        return self.for_request().complete(prompt)


class _AutoRequest(AutoLLMClient):
    def __init__(self, groq: LLMClient, gemini: LLMClient) -> None:
        super().__init__(groq, gemini)
        self.fallback_used = False

    def complete(self, prompt: str) -> LLMCompletion:
        primary_calls: tuple[ProviderCall, ...] = ()
        if not self.fallback_used:
            try:
                return self.groq.complete(prompt)
            except LLMError as exc:
                if exc.code not in _RETRYABLE | {"quota"}:
                    raise
                primary_calls = exc.provider_calls
                self.fallback_used = True
        try:
            completion = self.gemini.complete(prompt)
        except LLMError as exc:
            exc.provider_calls = primary_calls + exc.provider_calls
            exc.fallback_used = True
            raise
        return completion.model_copy(update={
            "provider_calls": primary_calls + completion.provider_calls,
            "fallback_used": True,
        })


class FakeLLMClient(LLMClient):
    """Deterministic LLM client for tests and key-less demos.

    Responds from a queue of canned responses or with a callable that
    maps each prompt to a response. Prompt capture can be enabled for tests.
    """

    def __init__(
        self,
        responses: Sequence[str] | None = None,
        responder: Callable[[str], str] | None = None,
        model: str = "fake-model",
        default_response: str = "SELECT 1",
        *,
        record_calls: bool = True,
    ) -> None:
        super().__init__(provider="fake", model=model)
        if responses is not None and responder is not None:
            raise ValueError("Provide either responses or responder, not both")
        self.responses = list(responses) if responses is not None else None
        self.responder = responder
        self.default_response = default_response
        self.record_calls = record_calls
        self.calls: list[str] = []

    def complete(self, prompt: str) -> LLMCompletion:
        if self.record_calls:
            self.calls.append(prompt)
        if self.responder is not None:
            text = self.responder(prompt)
        elif self.responses is not None:
            if not self.responses:
                raise LLMError("FakeLLMClient ran out of canned responses")
            text = self.responses.pop(0)
        else:
            text = self.default_response
        return LLMCompletion(
            text=text,
            model=self.model,
            usage=LLMUsage(
                prompt_tokens=len(prompt.split()),
                completion_tokens=len(text.split()),
            ),
        )


def create_client(cfg: Settings | None = None, *, mode: ProviderMode | None = None) -> LLMClient:
    """Build the LLM client configured in Settings (or the defaults)."""
    cfg = cfg if cfg is not None else settings
    selected = mode if mode is not None else cfg.llm_provider
    if selected in {"groq", "gemini", "auto"}:
        def cloud(provider: str) -> OpenAICompatibleClient:
            if provider == "groq":
                model, key, url = cfg.groq_model, cfg.groq_api_key, "https://api.groq.com/openai/v1"
            else:
                model, key, url = cfg.gemini_model, cfg.gemini_api_key, "https://generativelanguage.googleapis.com/v1beta/openai"
            return OpenAICompatibleClient(
                model=model, api_key=key, base_url=url, timeout=cfg.llm_timeout_seconds,
                provider=provider, retries=1,
            )
        if selected == "auto":
            return AutoLLMClient(cloud("groq"), cloud("gemini"))
        return cloud(selected)
    if selected == "fake":
        return FakeLLMClient(record_calls=False)
    if selected == "openai_compatible":
        return OpenAICompatibleClient(
            model=cfg.llm_model,
            api_key=cfg.llm_api_key,
            base_url=cfg.llm_base_url,
            timeout=cfg.llm_timeout_seconds,
        )
    raise ValueError("Unknown LLM provider")


def main() -> None:
    """Print the configured LLM provider and model (no API call)."""
    client = create_client()
    print(f"Provider: {client.provider}")
    print(f"Model: {client.model or '(not set)'}")
    api_key = getattr(client, "api_key", None)
    if api_key is not None:
        print("API key:", "configured" if api_key else "NOT configured")


if __name__ == "__main__":
    main()
