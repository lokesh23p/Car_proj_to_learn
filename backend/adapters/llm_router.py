"""LLM router with three-tier failover.

Routes ``complete()`` and ``stream()`` calls through, in order:

1. **Primary** — depends on ``LLM_PROVIDER``: Qwen cloud, Gemini, or disabled
   (``ollama`` / ``openai_compat``) so local-only dev stays on Ollama only.
2. **Secondary** — Ollama local (``LLM_MODEL_LOCAL`` or ``LLM_FALLBACK``).
3. **Fallback** — a structured :class:`LLMResponse` instructing the technician
   to check the LLM setup. The router never raises for the caller.

Uses LiteLLM (MIT) inside each adapter as the unified provider client. Per
``CLAUDE.md`` §9 — every provider hop is recorded so the audit log can show
which model actually answered.
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, AsyncIterator, Iterable, Sequence

if TYPE_CHECKING:
    from backend.adapters.gemini_adapter import GeminiAdapter
    from backend.adapters.ollama_adapter import OllamaAdapter
    from backend.adapters.qwen_cloud_adapter import QwenCloudAdapter

logger = logging.getLogger("autodiag.llm_router")

Message = dict[str, Any]


@dataclass
class LLMResponse:
    """Unified response object returned by every adapter."""

    text: str
    model: str
    provider: str
    latency_ms: float = 0.0
    finish_reason: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    raw: Any = None
    is_error: bool = False
    error: str | None = None
    fallback_chain: list[str] = field(default_factory=list)

    def to_audit_entry(self) -> dict[str, Any]:
        """Serialize the parts an :class:`AuditEntry` would care about."""
        return {
            "provider": self.provider,
            "model": self.model,
            "latency_ms": round(self.latency_ms, 2),
            "tokens": self.usage,
            "is_error": self.is_error,
            "fallback_chain": list(self.fallback_chain),
        }


class LLMRouter:
    """Three-tier LLM router: cloud → local → structured error.

    The router is the only object the agent layer is allowed to call. It
    abstracts provider selection, timeouts, retries, and the audit shape so
    that swapping models never touches business logic.
    """

    def __init__(
        self,
        primary: "QwenCloudAdapter | GeminiAdapter | None" = None,
        secondary: "OllamaAdapter | None" = None,
    ) -> None:
        self.primary = primary if (primary is not None and primary.is_configured) else None
        self.secondary = secondary
        self._provider_status: dict[str, bool] = {}

    def readiness_snapshot(self) -> dict[str, Any]:
        """Return redacted readiness information safe for startup logs."""
        configured = {
            "primary": bool(self.primary is not None),
            "secondary": bool(self.secondary is not None),
        }
        providers: dict[str, dict[str, Any]] = {}
        if self.primary is not None:
            providers[self.primary.name] = {
                "tier": "primary",
                "configured": True,
                "reachable": self._provider_status.get(self.primary.name),
            }
        if self.secondary is not None:
            providers[self.secondary.name] = {
                "tier": "secondary",
                "configured": True,
                "reachable": self._provider_status.get(self.secondary.name),
            }
        mode = "ready" if any(v is True for v in self._provider_status.values()) else "fallback_only"
        if not configured["primary"] and not configured["secondary"]:
            mode = "no_backend_configured"
        return {
            "mode": mode,
            "configured": configured,
            "providers": providers,
        }

    @classmethod
    def from_env(cls) -> "LLMRouter":
        """Build a router from environment variables. Late-imports the
        adapters so they can freely import :class:`LLMResponse` from here.
        """
        from backend.adapters.gemini_adapter import GeminiAdapter
        from backend.adapters.ollama_adapter import OllamaAdapter
        from backend.adapters.qwen_cloud_adapter import QwenCloudAdapter

        provider = (os.getenv("LLM_PROVIDER") or "").strip().lower()
        secondary = OllamaAdapter.from_env()

        primary: QwenCloudAdapter | GeminiAdapter | None = None
        if provider == "ollama":
            primary = None
        elif provider == "gemini":
            primary = GeminiAdapter.from_env()
        elif provider == "openai_compat":
            logger.warning(
                "LLM_PROVIDER=openai_compat has no dedicated adapter yet; "
                "using Ollama only until OpenAI-compatible routing is wired."
            )
            primary = None
        else:
            if provider and provider != "qwen_cloud":
                logger.warning(
                    "Unknown LLM_PROVIDER=%r — using Qwen cloud when configured "
                    "(same as qwen_cloud).",
                    provider,
                )
            primary = QwenCloudAdapter.from_env()

        return cls(primary=primary, secondary=secondary)

    async def health_check(self) -> dict[str, bool]:
        """Ping each provider once and log availability.

        Call this from the FastAPI ``lifespan`` startup hook so operators see
        immediately which providers are reachable.
        """
        results: dict[str, bool] = {}
        if self.primary is not None:
            ok = await self.primary.health_check()
            results[self.primary.name] = ok
            logger.info(
                "LLM provider %s: %s", self.primary.name, "OK" if ok else "UNAVAILABLE"
            )
        else:
            logger.info(
                "LLM primary tier skipped (LLM_PROVIDER=%r or cloud key unset)",
                (os.getenv("LLM_PROVIDER") or "").strip() or "default",
            )
        if self.secondary is not None:
            ok = await self.secondary.health_check()
            results[self.secondary.name] = ok
            logger.info(
                "LLM provider %s: %s", self.secondary.name, "OK" if ok else "UNAVAILABLE"
            )
        self._provider_status = results
        if not any(results.values()):
            logger.warning(
                "No LLM providers reachable. Router will return structured errors."
            )
        logger.info("LLM readiness summary: %s", self.readiness_snapshot())
        return results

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
        """Try each adapter in order; return the first success or a fallback.

        ``response_format={"type": "json_object"}`` is forwarded to the
        underlying provider so structured outputs work for both cloud and
        local Ollama (which gates JSON mode on the ``format`` field).
        """
        chain: list[str] = []
        last_error: str | None = None
        for adapter in self._adapters():
            chain.append(adapter.name)
            start = time.perf_counter()
            try:
                response = await adapter.complete(
                    messages=list(messages),
                    max_tokens=max_tokens,
                    temperature=temperature,
                    stop=list(stop) if stop else None,
                    response_format=response_format,
                    timeout=timeout,
                    **kwargs,
                )
                response.latency_ms = (time.perf_counter() - start) * 1000.0
                response.fallback_chain = list(chain)
                logger.info(
                    "llm.complete provider=%s model=%s latency_ms=%.1f tokens=%s",
                    response.provider,
                    response.model,
                    response.latency_ms,
                    response.usage,
                )
                return response
            except Exception as exc:  # noqa: BLE001 — failover boundary
                latency_ms = (time.perf_counter() - start) * 1000.0
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "llm.complete provider=%s failed after %.1fms: %s",
                    adapter.name,
                    latency_ms,
                    last_error,
                )
                continue
        return self._fallback_error(chain=chain, last_error=last_error)

    async def stream(
        self,
        messages: Sequence[Message],
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """Stream text chunks from the first adapter that produces one.

        If an adapter raises *before* the first chunk, the router falls
        through to the next provider. Once streaming has started, the
        connection is committed and errors propagate.
        """
        chain: list[str] = []
        last_error: str | None = None
        for adapter in self._adapters():
            chain.append(adapter.name)
            stream_iter = adapter.stream(messages=list(messages), **kwargs)
            try:
                first_chunk = await stream_iter.__anext__()
            except StopAsyncIteration:
                return
            except Exception as exc:  # noqa: BLE001
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "llm.stream provider=%s failed before first chunk: %s",
                    adapter.name,
                    last_error,
                )
                continue
            yield first_chunk
            async for chunk in stream_iter:
                yield chunk
            return
        err = self._fallback_error(chain=chain, last_error=last_error)
        yield err.text

    def _adapters(self) -> Iterable[Any]:
        if self.primary is not None:
            yield self.primary
        if self.secondary is not None:
            yield self.secondary

    @staticmethod
    def _fallback_error(*, chain: list[str], last_error: str | None) -> LLMResponse:
        msg = (
            "All LLM providers are unavailable. Please verify your LLM setup:\n"
            "  - Qwen: LLM_PROVIDER=qwen_cloud, QWEN_API_KEY, QWEN_API_BASE\n"
            "  - Gemini: LLM_PROVIDER=gemini, GEMINI_API_KEY (or GOOGLE_API_KEY)\n"
            "  - Local: start Ollama (`ollama serve`) and run "
            "`ollama pull` for LLM_MODEL_LOCAL / LLM_FALLBACK\n"
        )
        if last_error:
            msg += f"\nLast provider error: {last_error}"
        logger.error(
            "LLM router fallback engaged. chain=%s last_error=%s", chain, last_error
        )
        return LLMResponse(
            text=msg,
            model="none",
            provider="fallback",
            latency_ms=0.0,
            finish_reason="error",
            is_error=True,
            error=last_error or "no providers configured",
            fallback_chain=list(chain),
        )


_router_singleton: LLMRouter | None = None


def get_router() -> LLMRouter:
    """Return the process-wide :class:`LLMRouter`, building it on first call."""
    global _router_singleton
    if _router_singleton is None:
        _router_singleton = LLMRouter.from_env()
    return _router_singleton


def reset_router() -> None:
    """Drop the cached singleton. Used by tests."""
    global _router_singleton
    _router_singleton = None
