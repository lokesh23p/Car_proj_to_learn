"""Google Gemini adapter — thin wrapper around LiteLLM.

Uses the Google AI Studio / Gemini API via LiteLLM's ``gemini/<model>`` route.
Reads ``GEMINI_API_KEY`` or ``GOOGLE_API_KEY`` and ``LLM_MODEL_GEMINI`` from the
environment.
"""
from __future__ import annotations

import logging
import os
from typing import Any, AsyncIterator, Sequence

import litellm

from backend.adapters.llm_router import LLMResponse, Message
from backend.adapters.qwen_cloud_adapter import (
    _extract_chunk_text,
    _parse_litellm_response,
)

logger = logging.getLogger("autodiag.llm_router.gemini")

DEFAULT_MODEL = "gemini-2.0-flash"
DEFAULT_TIMEOUT = 60.0


class GeminiAdapter:
    """LiteLLM-backed adapter for Google Gemini."""

    name = "gemini"

    def __init__(
        self,
        api_key: str | None,
        model: str = DEFAULT_MODEL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "GeminiAdapter":
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or None
        raw_model = os.getenv("LLM_MODEL_GEMINI", DEFAULT_MODEL).strip()
        return cls(
            api_key=key,
            model=raw_model or DEFAULT_MODEL,
            timeout=float(os.getenv("LLM_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT))),
        )

    @property
    def is_configured(self) -> bool:
        if not self.api_key:
            return False
        placeholder = self.api_key.lower().strip()
        return not (
            placeholder.startswith("changeme")
            or placeholder == "your_key_here"
            or placeholder == ""
        )

    async def health_check(self) -> bool:
        if not self.is_configured:
            return False
        try:
            await litellm.acompletion(
                model=self._litellm_model(),
                messages=[{"role": "user", "content": "ping"}],
                api_key=self.api_key,
                max_tokens=1,
                timeout=min(self.timeout, 10.0),
            )
            return True
        except Exception as exc:  # noqa: BLE001
            logger.debug("gemini health_check failed: %s", exc)
            return False

    async def complete(
        self,
        messages: Sequence[Message],
        *,
        max_tokens: int | None = None,
        temperature: float = 0.2,
        stop: Sequence[str] | None = None,
        response_format: dict[str, Any] | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        params: dict[str, Any] = {
            "model": self._litellm_model(),
            "messages": list(messages),
            "api_key": self.api_key,
            "temperature": temperature,
            "timeout": timeout if timeout is not None else self.timeout,
        }
        if max_tokens is not None:
            params["max_tokens"] = max_tokens
        if stop:
            params["stop"] = list(stop)
        if response_format is not None:
            params["response_format"] = response_format
        params.update(kwargs)

        raw = await litellm.acompletion(**params)
        return _parse_litellm_response(raw, provider=self.name, model=self.model)

    async def stream(
        self,
        messages: Sequence[Message],
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        params: dict[str, Any] = {
            "model": self._litellm_model(),
            "messages": list(messages),
            "api_key": self.api_key,
            "temperature": kwargs.pop("temperature", 0.2),
            "timeout": kwargs.pop("timeout", self.timeout),
            "stream": True,
        }
        max_tokens = kwargs.pop("max_tokens", None)
        if max_tokens is not None:
            params["max_tokens"] = max_tokens
        stop = kwargs.pop("stop", None)
        if stop:
            params["stop"] = list(stop)
        response_format = kwargs.pop("response_format", None)
        if response_format is not None:
            params["response_format"] = response_format
        params.update(kwargs)

        stream = await litellm.acompletion(**params)
        async for chunk in stream:
            text = _extract_chunk_text(chunk)
            if text:
                yield text

    def _litellm_model(self) -> str:
        if self.model.startswith("gemini/"):
            return self.model
        return f"gemini/{self.model}"
