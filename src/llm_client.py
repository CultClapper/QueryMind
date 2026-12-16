"""Provider-independent LLM client.

The HTTP client uses a configured OpenAI-compatible
``/chat/completions`` endpoint. The default fake client supports tests
and keyless demos.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from http.client import HTTPException
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence

from pydantic import BaseModel

from .config import Settings, settings


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_PROVIDER_HTTP = urllib.request.build_opener(_NoRedirects())
_MAX_RESPONSE_BYTES = 1024 * 1024


class LLMError(RuntimeError):
    """Raised when an LLM request fails or returns unexpected output."""


class LLMUsage(BaseModel):
    """Token usage reported by the provider (fields may be unknown)."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMCompletion(BaseModel):
    """A completed LLM response."""

    text: str
    model: str
    usage: LLMUsage = LLMUsage()


class LLMClient(ABC):
    """Provider-independent LLM abstraction."""

    def __init__(self, provider: str, model: str) -> None:
        self.provider = provider
        self.model = model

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
    ) -> None:
        super().__init__(provider="openai_compatible", model=model)
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def complete(self, prompt: str) -> LLMCompletion:
        if not self.api_key:
            raise LLMError(
                "No LLM API key configured. Set LLM_API_KEY in .env, or use "
                "LLM_PROVIDER=fake for a deterministic client without a key."
            )
        if not self.model:
            raise LLMError(
                "No LLM model configured. Set LLM_MODEL in .env, or use "
                "LLM_PROVIDER=fake for a deterministic client without a key."
            )

        if not self.base_url:
            raise LLMError("No provider endpoint configured. Set LLM_BASE_URL in .env.")

        url = f"{self.base_url}/chat/completions"
        body = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
            }
        ).encode("utf-8")
        try:
            request = urllib.request.Request(
                url,
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
                method="POST",
            )
            with _PROVIDER_HTTP.open(request, timeout=self.timeout) as response:
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise LLMError("LLM response exceeded the size limit")
            payload = json.loads(raw)
        except urllib.error.HTTPError as exc:
            exc.close()
            raise LLMError(f"LLM request failed (HTTP {exc.code})") from None
        except (ValueError, RecursionError):
            raise LLMError("LLM request or response was invalid") from None
        except (OSError, HTTPException):
            raise LLMError("Could not reach the LLM provider") from None

        try:
            text = payload["choices"][0]["message"]["content"]
            usage = payload.get("usage") or {}
            if not isinstance(text, str) or self.api_key in text:
                raise TypeError
            token_usage = {
                key: value
                for key in ("prompt_tokens", "completion_tokens")
                if type(value := usage.get(key)) is int and 0 <= value <= 2**31 - 1
            }
        except (AttributeError, KeyError, IndexError, TypeError):
            raise LLMError("Unexpected LLM response") from None
        return LLMCompletion(text=text, model=self.model, usage=LLMUsage(**token_usage))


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


def create_client(cfg: Settings | None = None) -> LLMClient:
    """Build the LLM client configured in Settings (or the defaults)."""
    cfg = cfg if cfg is not None else settings
    if cfg.llm_provider == "fake":
        return FakeLLMClient(record_calls=False)
    if cfg.llm_provider == "openai_compatible":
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
