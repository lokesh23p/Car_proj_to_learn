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

DEFAULT_MODEL = "gemini-3-flash-preview"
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

    def _thinking_params(self, response_format: dict[str, Any] | None) -> dict[str, Any]:
        """Return the extra_body dict that disables Gemini 3 thinking on JSON calls.

        The top-level ``thinking`` key is silently dropped by many LiteLLM versions
        because it has no registered mapping for the Gemini provider. ``extra_body``
        bypasses LiteLLM's parameter routing and lands directly in the Gemini REST
        request body, so ``generationConfig.thinkingConfig.thinkingBudget = 0`` is
        guaranteed to reach the API.

        Set GEMINI3_THINKING_BUDGET=1 in .env to re-enable thinking (e.g. when the
        caller explicitly needs reasoning for a non-JSON task).
        """
        if "gemini-3" not in self.model.lower():
            return {}
        if response_format is None or response_format.get("type") != "json_object":
            return {}
        if os.getenv("GEMINI3_THINKING_BUDGET", "0").strip() != "0":
            return {}
        return {"generationConfig": {"thinkingConfig": {"thinkingBudget": 0}}}

    def _clamp_temperature(self, temperature: float) -> float:
        """Clamp temperature to >= 1.0 for Gemini 3 models.

        LiteLLM warns that temperature < 1.0 can cause infinite-loop or
        malformed-output behaviour on gemini-3-* models. Values at or above
        1.0 are returned unchanged; other model families are unaffected.
        """
        if "gemini-3" in self.model.lower() and temperature < 1.0:
            logger.warning(
                "Gemini 3 requires temperature >= 1.0; clamping %.2f → 1.0 "
                "(LiteLLM: sub-1.0 temperature may cause infinite loops on Gemini 3)",
                temperature,
            )
            return 1.0
        return temperature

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
            "temperature": self._clamp_temperature(temperature),
            "timeout": timeout if timeout is not None else self.timeout,
        }
        if max_tokens is not None:
            params["max_tokens"] = max_tokens
        if stop:
            params["stop"] = list(stop)
        if response_format is not None:
            params["response_format"] = response_format
        params.update(kwargs)
        # Merge thinking config into extra_body after kwargs so caller-supplied
        # extra_body keys are preserved and thinking budget always takes effect.
        thinking_extra = self._thinking_params(response_format)
        if thinking_extra:
            existing_extra = params.get("extra_body") or {}
            params["extra_body"] = {**existing_extra, **thinking_extra}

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
            "temperature": self._clamp_temperature(kwargs.pop("temperature", 0.2)),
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
