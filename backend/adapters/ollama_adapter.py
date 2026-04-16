"""Ollama local LLM adapter — thin wrapper around LiteLLM.

Routes through LiteLLM's ``ollama_chat/<model>`` provider and uses the
``ollama`` SDK for one extra responsibility: checking on startup that the
target model is actually pulled, so the technician sees an actionable
warning instead of a runtime 404.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, AsyncIterator, Sequence

import litellm

from backend.adapters.llm_router import LLMResponse, Message
from backend.adapters.qwen_cloud_adapter import (
    _extract_chunk_text,
    _parse_litellm_response,
)

logger = logging.getLogger("autodiag.llm_router.ollama")

DEFAULT_HOST = "http://localhost:11434"
DEFAULT_MODEL = "qwen3:8b"
DEFAULT_TIMEOUT = 120.0


class OllamaAdapter:
    """LiteLLM-backed adapter for a local Ollama daemon."""

    name = "ollama"

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        model: str = DEFAULT_MODEL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.host = host.rstrip("/")
        self.model = model
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "OllamaAdapter":
        local = (os.getenv("LLM_MODEL_LOCAL") or "").strip()
        if local:
            model = local
        else:
            fallback = os.getenv("LLM_FALLBACK", f"ollama/{DEFAULT_MODEL}")
            model = (
                fallback.split("/", 1)[1] if fallback.startswith("ollama/") else fallback
            )
        return cls(
            host=os.getenv("OLLAMA_HOST", DEFAULT_HOST),
            model=model or DEFAULT_MODEL,
            timeout=float(os.getenv("LLM_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT))),
        )

    @property
    def is_configured(self) -> bool:
        return True  # Ollama is always available as a fallback target.

    async def health_check(self) -> bool:
        """Ping the daemon and warn if the configured model is missing."""
        try:
            import ollama  # local import keeps the dep optional at module load

            client = ollama.AsyncClient(host=self.host)
            listing = await client.list()
            models = {m.get("name") or m.get("model") for m in listing.get("models", [])}
            if self.model not in models and not any(
                (n or "").startswith(self.model.split(":", 1)[0]) for n in models
            ):
                logger.warning(
                    "Ollama model %r not found on %s. Run: ollama pull %s",
                    self.model,
                    self.host,
                    self.model,
                )
            return True
        except Exception as exc:  # noqa: BLE001
            logger.debug("ollama health_check failed: %s", exc)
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
            "api_base": self.host,
            "temperature": temperature,
            "timeout": timeout if timeout is not None else self.timeout,
        }
        if max_tokens is not None:
            params["max_tokens"] = max_tokens
        if stop:
            params["stop"] = list(stop)
        if response_format is not None:
            params["response_format"] = response_format
            if response_format.get("type") == "json_object":
                params["format"] = "json"  # native Ollama JSON mode
        params.update(kwargs)

        raw = await litellm.acompletion(**params)
        return _parse_litellm_response(raw, provider=self.name, model=self.model)

    async def stream(
        self,
        messages: Sequence[Message],
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """Yield text chunks as the local model generates them."""
        params: dict[str, Any] = {
            "model": self._litellm_model(),
            "messages": list(messages),
            "api_base": self.host,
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
            if response_format.get("type") == "json_object":
                params["format"] = "json"
        params.update(kwargs)

        stream = await litellm.acompletion(**params)
        async for chunk in stream:
            text = _extract_chunk_text(chunk)
            if text:
                yield text

    def _litellm_model(self) -> str:
        """LiteLLM uses ``ollama_chat/<model>`` for chat-formatted calls."""
        return f"ollama_chat/{self.model}"
