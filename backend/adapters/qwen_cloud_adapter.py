"""Qwen3-Plus cloud adapter — thin wrapper around LiteLLM.

Talks to the DashScope OpenAI-compatible endpoint by default. Reads
``QWEN_API_KEY``, ``QWEN_API_BASE``, and ``LLM_PRIMARY`` from the
environment so the router can decide whether the adapter is configured
without inspecting the network.
"""
from __future__ import annotations

import logging
import os
from typing import Any, AsyncIterator, Sequence

import litellm

from backend.adapters.llm_router import LLMResponse, Message

logger = logging.getLogger("autodiag.llm_router.qwen_cloud")

DEFAULT_API_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "qwen-plus"
DEFAULT_TIMEOUT = 30.0


class QwenCloudAdapter:
    """LiteLLM-backed adapter for the Qwen3-Plus cloud API."""

    name = "qwen_cloud"

    def __init__(
        self,
        api_key: str | None,
        api_base: str = DEFAULT_API_BASE,
        model: str = DEFAULT_MODEL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.api_key = api_key
        self.api_base = api_base
        self.model = model
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "QwenCloudAdapter":
        model = os.getenv("LLM_PRIMARY") or os.getenv("LLM_MODEL_CLOUD") or DEFAULT_MODEL
        return cls(
            api_key=os.getenv("QWEN_API_KEY") or None,
            api_base=os.getenv("QWEN_API_BASE", DEFAULT_API_BASE),
            model=model,
            timeout=float(os.getenv("LLM_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT))),
        )

    @property
    def is_configured(self) -> bool:
        """True only when an API key is present and not a placeholder."""
        if not self.api_key:
            return False
        placeholder = self.api_key.lower()
        return not (placeholder.startswith("changeme") or placeholder == "your_key_here")

    async def health_check(self) -> bool:
        """Single-token completion used as a liveness probe."""
        if not self.is_configured:
            return False
        try:
            await litellm.acompletion(
                model=self._litellm_model(),
                messages=[{"role": "user", "content": "ping"}],
                api_key=self.api_key,
                api_base=self.api_base,
                max_tokens=1,
                timeout=min(self.timeout, 10.0),
            )
            return True
        except Exception as exc:  # noqa: BLE001
            logger.debug("qwen_cloud health_check failed: %s", exc)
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
            "api_base": self.api_base,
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
        """Yield text chunks as they arrive from the cloud."""
        params: dict[str, Any] = {
            "model": self._litellm_model(),
            "messages": list(messages),
            "api_key": self.api_key,
            "api_base": self.api_base,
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
        """LiteLLM routes ``openai/<model>`` through the OpenAI-compat client."""
        if "/" in self.model:
            return self.model
        return f"openai/{self.model}"


def _parse_litellm_response(raw: Any, *, provider: str, model: str) -> LLMResponse:
    """Normalize a LiteLLM/OpenAI-shaped response into :class:`LLMResponse`."""
    text = ""
    finish: str | None = None
    usage: dict[str, int] = {}
    try:
        choice = raw.choices[0]
        msg = getattr(choice, "message", None)
        if msg is not None:
            text = getattr(msg, "content", "") or ""
        finish = getattr(choice, "finish_reason", None)
        u = getattr(raw, "usage", None)
        if u is not None:
            usage = {
                "prompt_tokens": int(getattr(u, "prompt_tokens", 0) or 0),
                "completion_tokens": int(getattr(u, "completion_tokens", 0) or 0),
                "total_tokens": int(getattr(u, "total_tokens", 0) or 0),
            }
    except (AttributeError, IndexError, TypeError) as exc:
        logger.warning("Could not parse provider=%s response: %s", provider, exc)
    return LLMResponse(
        text=text,
        model=model,
        provider=provider,
        finish_reason=finish,
        usage=usage,
        raw=raw,
    )


def _extract_chunk_text(chunk: Any) -> str:
    """Pull the delta text out of a streaming chunk in a tolerant way."""
    try:
        choice = chunk.choices[0]
    except (AttributeError, IndexError, TypeError):
        return ""
    delta = getattr(choice, "delta", None)
    if delta is not None:
        content = getattr(delta, "content", None)
        if content:
            return str(content)
    msg = getattr(choice, "message", None)
    if msg is not None:
        content = getattr(msg, "content", None)
        if content:
            return str(content)
    return ""
