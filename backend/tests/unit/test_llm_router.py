"""Unit tests for backend.adapters.llm_router — failover, JSON, streaming."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, patch

import pytest

from backend.adapters.gemini_adapter import GeminiAdapter
from backend.adapters.llm_router import LLMResponse, LLMRouter
from backend.adapters.ollama_adapter import OllamaAdapter
from backend.adapters.qwen_cloud_adapter import QwenCloudAdapter


# ── helpers ──────────────────────────────────────────────────────────


def _fake_litellm_response(text: str) -> Any:
    """Build a SimpleNamespace shaped like a LiteLLM/OpenAI completion."""
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=text),
                finish_reason="stop",
            )
        ],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=20, total_tokens=30),
    )


def _chunk(text: str) -> Any:
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=None)]
    )


async def _async_chunk_stream(chunks: list[str]) -> AsyncIterator[Any]:
    for c in chunks:
        yield _chunk(c)


def _make_router(*, primary_configured: bool = True) -> tuple[LLMRouter, QwenCloudAdapter, OllamaAdapter]:
    primary = QwenCloudAdapter(
        api_key="sk-test" if primary_configured else None,
        api_base="https://example.test/v1",
        model="qwen-plus",
    )
    secondary = OllamaAdapter(host="http://localhost:11434", model="qwen3:8b")
    router = LLMRouter(primary=primary, secondary=secondary)
    return router, primary, secondary


# ── failover ─────────────────────────────────────────────────────────


class TestFailover:
    @pytest.mark.asyncio
    async def test_primary_succeeds_secondary_not_called(self) -> None:
        router, primary, secondary = _make_router()
        primary.complete = AsyncMock(  # type: ignore[method-assign]
            return_value=LLMResponse(text="cloud answer", model="qwen-plus", provider="qwen_cloud")
        )
        secondary.complete = AsyncMock()  # type: ignore[method-assign]

        resp = await router.complete([{"role": "user", "content": "hi"}])

        assert resp.text == "cloud answer"
        assert resp.provider == "qwen_cloud"
        assert resp.fallback_chain == ["qwen_cloud"]
        primary.complete.assert_awaited_once()
        secondary.complete.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_primary_fails_secondary_called(self) -> None:
        router, primary, secondary = _make_router()
        primary.complete = AsyncMock(side_effect=TimeoutError("upstream timeout"))  # type: ignore[method-assign]
        secondary.complete = AsyncMock(  # type: ignore[method-assign]
            return_value=LLMResponse(text="local answer", model="qwen3:8b", provider="ollama")
        )

        resp = await router.complete([{"role": "user", "content": "hi"}])

        assert resp.text == "local answer"
        assert resp.provider == "ollama"
        assert resp.fallback_chain == ["qwen_cloud", "ollama"]
        primary.complete.assert_awaited_once()
        secondary.complete.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_both_fail_returns_structured_error(self) -> None:
        router, primary, secondary = _make_router()
        primary.complete = AsyncMock(side_effect=ConnectionError("dns fail"))  # type: ignore[method-assign]
        secondary.complete = AsyncMock(side_effect=ConnectionError("daemon down"))  # type: ignore[method-assign]

        resp = await router.complete([{"role": "user", "content": "hi"}])

        assert resp.is_error is True
        assert resp.provider == "fallback"
        assert "ollama pull" in resp.text
        assert "QWEN_API_KEY" in resp.text
        assert "GEMINI_API_KEY" in resp.text
        assert resp.fallback_chain == ["qwen_cloud", "ollama"]
        assert resp.error is not None
        assert "ConnectionError" in resp.error

    @pytest.mark.asyncio
    async def test_unconfigured_primary_skipped(self) -> None:
        router, _primary, secondary = _make_router(primary_configured=False)
        assert router.primary is None
        secondary.complete = AsyncMock(  # type: ignore[method-assign]
            return_value=LLMResponse(text="local", model="qwen3:8b", provider="ollama")
        )

        resp = await router.complete([{"role": "user", "content": "hi"}])

        assert resp.fallback_chain == ["ollama"]
        assert resp.text == "local"

    @pytest.mark.asyncio
    async def test_no_providers_returns_fallback(self) -> None:
        router = LLMRouter(primary=None, secondary=None)
        resp = await router.complete([{"role": "user", "content": "hi"}])
        assert resp.is_error is True
        assert resp.fallback_chain == []
        assert "LLM providers are unavailable" in resp.text


# ── audit shape ──────────────────────────────────────────────────────


class TestAuditShape:
    @pytest.mark.asyncio
    async def test_to_audit_entry_has_required_keys(self) -> None:
        router, primary, _secondary = _make_router()
        primary.complete = AsyncMock(  # type: ignore[method-assign]
            return_value=LLMResponse(
                text="ok",
                model="qwen-plus",
                provider="qwen_cloud",
                usage={"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12},
            )
        )
        resp = await router.complete([{"role": "user", "content": "x"}])
        entry = resp.to_audit_entry()
        assert entry["provider"] == "qwen_cloud"
        assert entry["model"] == "qwen-plus"
        assert entry["tokens"]["total_tokens"] == 12
        assert "latency_ms" in entry
        assert entry["fallback_chain"] == ["qwen_cloud"]
        assert entry["is_error"] is False

    @pytest.mark.asyncio
    async def test_latency_recorded_on_failover(self) -> None:
        router, primary, secondary = _make_router()
        primary.complete = AsyncMock(side_effect=TimeoutError("nope"))  # type: ignore[method-assign]
        secondary.complete = AsyncMock(  # type: ignore[method-assign]
            return_value=LLMResponse(text="ok", model="qwen3:8b", provider="ollama")
        )
        resp = await router.complete([{"role": "user", "content": "x"}])
        assert resp.latency_ms >= 0.0


# ── JSON response parsing ────────────────────────────────────────────


class TestJSONResponse:
    @pytest.mark.asyncio
    async def test_qwen_adapter_parses_json_content(self) -> None:
        adapter = QwenCloudAdapter(api_key="sk-test", model="qwen-plus")
        payload = {"diagnosis": "P0301", "confidence": 0.91}
        fake = _fake_litellm_response(json.dumps(payload))
        with patch("backend.adapters.qwen_cloud_adapter.litellm.acompletion", new=AsyncMock(return_value=fake)):
            resp = await adapter.complete(
                messages=[{"role": "user", "content": "diagnose"}],
                response_format={"type": "json_object"},
            )
        assert json.loads(resp.text) == payload
        assert resp.usage["total_tokens"] == 30
        assert resp.finish_reason == "stop"

    @pytest.mark.asyncio
    async def test_ollama_adapter_sets_format_json(self) -> None:
        adapter = OllamaAdapter()
        captured: dict[str, Any] = {}

        async def fake_acompletion(**kwargs: Any) -> Any:
            captured.update(kwargs)
            return _fake_litellm_response('{"ok": true}')

        with patch("backend.adapters.ollama_adapter.litellm.acompletion", new=fake_acompletion):
            await adapter.complete(
                messages=[{"role": "user", "content": "x"}],
                response_format={"type": "json_object"},
            )
        assert captured.get("format") == "json"
        assert captured["response_format"] == {"type": "json_object"}

    @pytest.mark.asyncio
    async def test_router_forwards_response_format(self) -> None:
        router, primary, _secondary = _make_router()
        spy = AsyncMock(return_value=LLMResponse(text="{}", model="qwen-plus", provider="qwen_cloud"))
        primary.complete = spy  # type: ignore[method-assign]

        await router.complete(
            [{"role": "user", "content": "x"}],
            response_format={"type": "json_object"},
            max_tokens=128,
            temperature=0.0,
            stop=["</s>"],
        )

        kwargs = spy.await_args.kwargs
        assert kwargs["response_format"] == {"type": "json_object"}
        assert kwargs["max_tokens"] == 128
        assert kwargs["temperature"] == 0.0
        assert kwargs["stop"] == ["</s>"]


# ── streaming ────────────────────────────────────────────────────────


class TestStreaming:
    @pytest.mark.asyncio
    async def test_router_assembles_chunks_from_primary(self) -> None:
        router, primary, secondary = _make_router()

        async def fake_stream(messages: Any, **kwargs: Any) -> AsyncIterator[str]:
            for piece in ["Hel", "lo, ", "world"]:
                yield piece

        primary.stream = fake_stream  # type: ignore[method-assign]
        secondary.stream = AsyncMock()  # type: ignore[method-assign]

        chunks = [c async for c in router.stream([{"role": "user", "content": "hi"}])]

        assert "".join(chunks) == "Hello, world"
        secondary.stream.assert_not_called()

    @pytest.mark.asyncio
    async def test_router_falls_through_when_primary_stream_fails_first_chunk(self) -> None:
        router, primary, secondary = _make_router()

        async def failing_stream(messages: Any, **kwargs: Any) -> AsyncIterator[str]:
            raise ConnectionError("upstream gone")
            yield  # pragma: no cover

        async def good_stream(messages: Any, **kwargs: Any) -> AsyncIterator[str]:
            for piece in ["fall", "back"]:
                yield piece

        primary.stream = failing_stream  # type: ignore[method-assign]
        secondary.stream = good_stream  # type: ignore[method-assign]

        chunks = [c async for c in router.stream([{"role": "user", "content": "hi"}])]
        assert "".join(chunks) == "fallback"

    @pytest.mark.asyncio
    async def test_router_emits_fallback_text_when_all_streams_fail(self) -> None:
        router, primary, secondary = _make_router()

        async def failing(messages: Any, **kwargs: Any) -> AsyncIterator[str]:
            raise RuntimeError("dead")
            yield  # pragma: no cover

        primary.stream = failing  # type: ignore[method-assign]
        secondary.stream = failing  # type: ignore[method-assign]

        chunks = [c async for c in router.stream([{"role": "user", "content": "hi"}])]
        joined = "".join(chunks)
        assert "LLM providers are unavailable" in joined

    @pytest.mark.asyncio
    async def test_qwen_adapter_stream_yields_chunk_text(self) -> None:
        adapter = QwenCloudAdapter(api_key="sk-test", model="qwen-plus")
        with patch(
            "backend.adapters.qwen_cloud_adapter.litellm.acompletion",
            new=AsyncMock(return_value=_async_chunk_stream(["A", "B", "C"])),
        ):
            chunks = [c async for c in adapter.stream(messages=[{"role": "user", "content": "x"}])]
        assert chunks == ["A", "B", "C"]


# ── adapter configuration ────────────────────────────────────────────


class TestAdapterConfiguration:
    def test_qwen_adapter_unconfigured_without_key(self) -> None:
        assert QwenCloudAdapter(api_key=None).is_configured is False
        assert QwenCloudAdapter(api_key="").is_configured is False
        assert QwenCloudAdapter(api_key="your_key_here").is_configured is False
        assert QwenCloudAdapter(api_key="changeme-qwen-key").is_configured is False

    def test_qwen_adapter_configured_with_real_key(self) -> None:
        assert QwenCloudAdapter(api_key="sk-actual").is_configured is True

    def test_router_drops_unconfigured_primary(self) -> None:
        primary = QwenCloudAdapter(api_key=None)
        router = LLMRouter(primary=primary, secondary=OllamaAdapter())
        assert router.primary is None
        assert router.secondary is not None

    def test_qwen_litellm_model_prefix(self) -> None:
        assert QwenCloudAdapter(api_key="k", model="qwen-plus")._litellm_model() == "openai/qwen-plus"
        assert QwenCloudAdapter(api_key="k", model="openai/qwen-max")._litellm_model() == "openai/qwen-max"

    def test_ollama_litellm_model_prefix(self) -> None:
        assert OllamaAdapter(model="qwen3:8b")._litellm_model() == "ollama_chat/qwen3:8b"

    def test_ollama_from_env_strips_prefix(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LLM_FALLBACK", "ollama/llama3.2:3b")
        monkeypatch.delenv("LLM_MODEL_LOCAL", raising=False)
        adapter = OllamaAdapter.from_env()
        assert adapter.model == "llama3.2:3b"

    def test_ollama_from_env_prefers_llm_model_local(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("LLM_MODEL_LOCAL", "mistral:7b")
        monkeypatch.setenv("LLM_FALLBACK", "ollama/qwen3:8b")
        adapter = OllamaAdapter.from_env()
        assert adapter.model == "mistral:7b"

    def test_qwen_from_env_uses_llm_model_cloud_when_primary_unset(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("LLM_PRIMARY", raising=False)
        monkeypatch.setenv("LLM_MODEL_CLOUD", "qwen-turbo")
        monkeypatch.setenv("QWEN_API_KEY", "sk-test")
        adapter = QwenCloudAdapter.from_env()
        assert adapter.model == "qwen-turbo"

    def test_readiness_snapshot_redacts_secrets_and_reports_mode(self) -> None:
        router = LLMRouter(primary=None, secondary=None)
        snapshot = router.readiness_snapshot()
        assert snapshot["mode"] == "no_backend_configured"
        assert "sk-" not in json.dumps(snapshot)


class TestLLMProviderEnv:
    def test_llm_provider_gemini_sets_primary(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LLM_PROVIDER", "gemini")
        monkeypatch.setenv("GEMINI_API_KEY", "sk-real-gemini")
        from backend.adapters import llm_router as lr

        lr.reset_router()
        try:
            router = lr.LLMRouter.from_env()
            assert router.primary is not None
            assert router.primary.name == "gemini"
        finally:
            lr.reset_router()

    def test_llm_provider_ollama_skips_qwen_even_with_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("LLM_PROVIDER", "ollama")
        monkeypatch.setenv("QWEN_API_KEY", "sk-test")
        from backend.adapters import llm_router as lr

        lr.reset_router()
        try:
            router = lr.LLMRouter.from_env()
            assert router.primary is None
            assert router.secondary is not None
        finally:
            lr.reset_router()


class TestGeminiAdapter:
    def test_gemini_unconfigured_without_key(self) -> None:
        assert GeminiAdapter(api_key=None).is_configured is False
        assert GeminiAdapter(api_key="your_key_here").is_configured is False

    def test_gemini3_clamps_temperature_zero_to_1(self) -> None:
        """Gemini 3 models require temperature >= 1.0.
        LiteLLM warns that temperature < 1.0 can cause infinite-loop behavior
        on Gemini 3. The supervisor calls with temperature=0.0 — must be clamped."""
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-3-flash-preview")
        assert adapter._clamp_temperature(0.0) == 1.0

    def test_gemini3_clamps_fractional_temperature_to_1(self) -> None:
        """Any sub-1.0 temperature on a gemini-3 model must be clamped."""
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-3-flash-preview")
        assert adapter._clamp_temperature(0.5) == 1.0

    def test_gemini3_passes_temperature_above_1_unchanged(self) -> None:
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-3-flash-preview")
        assert adapter._clamp_temperature(1.0) == 1.0
        assert adapter._clamp_temperature(1.5) == 1.5

    def test_non_gemini3_model_preserves_low_temperature(self) -> None:
        """Gemini 2.x models must NOT have temperature clamped."""
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-2.5-flash")
        assert adapter._clamp_temperature(0.0) == 0.0
        assert adapter._clamp_temperature(0.2) == 0.2

    @pytest.mark.asyncio
    async def test_gemini3_complete_clamps_temperature_in_litellm_call(self) -> None:
        """The clamp must be applied before the LiteLLM call, not just in the helper."""
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-3-flash-preview")
        captured: dict[str, Any] = {}

        async def fake_acompletion(**kwargs: Any) -> Any:
            captured.update(kwargs)
            return _fake_litellm_response("ok")

        with patch("backend.adapters.gemini_adapter.litellm.acompletion", new=fake_acompletion):
            await adapter.complete(
                messages=[{"role": "user", "content": "ping"}],
                temperature=0.0,
            )
        assert captured["temperature"] == 1.0

    def test_gemini_litellm_model_prefix(self) -> None:
        assert (
            GeminiAdapter(api_key="k", model="gemini-3-flash")._litellm_model()
            == "gemini/gemini-3-flash"
        )
        assert (
            GeminiAdapter(api_key="k", model="gemini/gemini-1.5-flash")._litellm_model()
            == "gemini/gemini-1.5-flash"
        )

    @pytest.mark.asyncio
    async def test_gemini_adapter_stream_yields_chunk_text(self) -> None:
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-3-flash")
        with patch(
            "backend.adapters.gemini_adapter.litellm.acompletion",
            new=AsyncMock(return_value=_async_chunk_stream(["x", "y"])),
        ):
            chunks = [c async for c in adapter.stream(messages=[{"role": "user", "content": "z"}])]
        assert chunks == ["x", "y"]

    # ── Issue 1: Gemini 3 thinking-token truncation ───────────────────

    @pytest.mark.asyncio
    async def test_gemini3_truncated_json_causes_parse_failure(self) -> None:
        """39-char truncated response must yield zero diagnoses (pre-fix regression guard)."""
        from backend.agents.diagnostic_agent import DiagnosticAgent

        truncated = '{  "diagnoses": [  { "cause":'
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-3-flash-preview")
        with patch(
            "backend.adapters.gemini_adapter.litellm.acompletion",
            new=AsyncMock(return_value=_fake_litellm_response(truncated)),
        ):
            resp = await adapter.complete(
                messages=[{"role": "user", "content": "diagnose"}],
                max_tokens=800,
                response_format={"type": "json_object"},
            )
        agent = DiagnosticAgent()
        parsed = agent._parse_diagnoses(resp.text)
        assert parsed == [], "truncated JSON must yield zero diagnoses"

    @pytest.mark.asyncio
    async def test_gemini3_json_call_disables_thinking_via_extra_body(self) -> None:
        """complete() must disable thinking via extra_body → generationConfig.thinkingConfig.

        The top-level 'thinking' key is silently dropped by LiteLLM on many versions.
        extra_body bypasses LiteLLM's parameter mapping and reaches the Gemini API directly.
        """
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-3-flash-preview")
        captured: dict[str, Any] = {}

        async def fake_acompletion(**kwargs: Any) -> Any:
            captured.update(kwargs)
            return _fake_litellm_response('{"diagnoses": []}')

        with patch("backend.adapters.gemini_adapter.litellm.acompletion", new=fake_acompletion):
            await adapter.complete(
                messages=[{"role": "user", "content": "diagnose"}],
                max_tokens=800,
                response_format={"type": "json_object"},
            )
        assert "extra_body" in captured, "extra_body must be present in the LiteLLM call"
        assert "thinking" not in captured, "top-level thinking key must not be used (silently dropped)"
        thinking_cfg = captured["extra_body"]["generationConfig"]["thinkingConfig"]
        assert thinking_cfg["thinkingBudget"] == 0

    @pytest.mark.asyncio
    async def test_gemini3_extra_body_merges_with_caller_supplied_extra_body(self) -> None:
        """Caller-supplied extra_body keys must be preserved alongside thinking config."""
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-3-flash-preview")
        captured: dict[str, Any] = {}

        async def fake_acompletion(**kwargs: Any) -> Any:
            captured.update(kwargs)
            return _fake_litellm_response('{"diagnoses": []}')

        with patch("backend.adapters.gemini_adapter.litellm.acompletion", new=fake_acompletion):
            await adapter.complete(
                messages=[{"role": "user", "content": "diagnose"}],
                response_format={"type": "json_object"},
                extra_body={"someCallerKey": "callerValue"},
            )
        extra = captured["extra_body"]
        assert extra["someCallerKey"] == "callerValue", "caller extra_body keys must be preserved"
        assert extra["generationConfig"]["thinkingConfig"]["thinkingBudget"] == 0

    @pytest.mark.asyncio
    async def test_gemini3_stream_does_not_disable_thinking(self) -> None:
        """stream() must NOT inject thinking params — only complete() does."""
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-3-flash-preview")
        captured: dict[str, Any] = {}

        async def fake_acompletion(**kwargs: Any) -> Any:
            captured.update(kwargs)
            return _async_chunk_stream([])

        with patch("backend.adapters.gemini_adapter.litellm.acompletion", new=fake_acompletion):
            _ = [c async for c in adapter.stream(messages=[{"role": "user", "content": "x"}])]
        assert "thinking" not in captured

    @pytest.mark.asyncio
    async def test_gemini3_full_json_parses_to_one_diagnosis(self) -> None:
        """With thinking disabled the full JSON response must parse into >= 1 Diagnosis."""
        import json as _json
        from backend.agents.diagnostic_agent import DiagnosticAgent

        full_json = _json.dumps({
            "diagnoses": [{
                "cause": "Cylinder 1 misfire — spark plug fouled",
                "confidence": 0.82,
                "evidence": ["P0301"],
                "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                "severity": "warning",
                "recommended_action": "Replace spark plug",
            }]
        })
        adapter = GeminiAdapter(api_key="sk-test", model="gemini-3-flash-preview")
        with patch(
            "backend.adapters.gemini_adapter.litellm.acompletion",
            new=AsyncMock(return_value=_fake_litellm_response(full_json)),
        ):
            resp = await adapter.complete(
                messages=[{"role": "user", "content": "diagnose"}],
                max_tokens=800,
                response_format={"type": "json_object"},
            )
        agent = DiagnosticAgent()
        parsed = agent._parse_diagnoses(resp.text)
        assert len(parsed) >= 1
        assert parsed[0]["confidence"] == pytest.approx(0.82, abs=1e-6)
