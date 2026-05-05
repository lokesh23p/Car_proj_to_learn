"""Unit tests for backend.agents.supervisor_agent — intent classification + routing."""
from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest

from backend.adapters.llm_router import LLMResponse
from backend.agents.supervisor_agent import (
    DEFAULT_INTENT,
    SUPERVISOR_PROMPT,
    SupervisorAgent,
    _parse_intent,
    _state_summary,
)
from backend.core.state import DiagnosticState, empty_state


# ── helpers ──────────────────────────────────────────────────────────


def _make_state(user_text: str, **overrides: Any) -> DiagnosticState:
    s = empty_state("sess-test")
    s["messages"] = [{"role": "user", "content": user_text}]
    for k, v in overrides.items():
        s[k] = v  # type: ignore[literal-required]
    return s


def _llm_returning(text: str) -> Any:
    """Mock LLM that returns an ``LLMResponse`` with the given text."""
    llm = AsyncMock()
    llm.complete = AsyncMock(
        return_value=LLMResponse(text=text, model="qwen-plus", provider="qwen_cloud")
    )
    return llm


# ── routing tests ────────────────────────────────────────────────────


class TestRouting:
    @pytest.mark.asyncio
    async def test_scan_intent(self) -> None:
        agent = SupervisorAgent(llm=_llm_returning("scan"))
        state = _make_state("scan my car")
        result = await agent.execute(state)
        assert result["next_agent"] == "scan"

    @pytest.mark.asyncio
    async def test_diagnostic_intent_with_dtcs(self) -> None:
        agent = SupervisorAgent(llm=_llm_returning("diagnostic"))
        state = _make_state(
            "why is my check engine light on?",
            dtc_codes=[
                {"code": "P0301", "description": "misfire", "severity": "warning", "pending": False}
            ],
        )
        result = await agent.execute(state)
        assert result["next_agent"] == "diagnostic"

    @pytest.mark.asyncio
    async def test_troubleshoot_intent_with_diagnoses(self) -> None:
        agent = SupervisorAgent(llm=_llm_returning("troubleshoot"))
        state = _make_state(
            "how do I replace the spark plug?",
            diagnoses=[
                {
                    "id": "d1",
                    "summary": "spark plug failed cyl 1",
                    "confidence": 0.92,
                    "evidence": [],
                    "alternatives": [],
                }
            ],
            selected_part_uid="PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1",
        )
        result = await agent.execute(state)
        assert result["next_agent"] == "troubleshoot"

    @pytest.mark.asyncio
    async def test_knowledge_intent(self) -> None:
        agent = SupervisorAgent(llm=_llm_returning("knowledge"))
        state = _make_state("what's the torque spec for the oil drain plug?")
        result = await agent.execute(state)
        assert result["next_agent"] == "knowledge"

    @pytest.mark.asyncio
    async def test_end_intent_normalized_to_uppercase(self) -> None:
        agent = SupervisorAgent(llm=_llm_returning("end"))
        state = _make_state("thanks bye")
        result = await agent.execute(state)
        assert result["next_agent"] == "END"

    @pytest.mark.asyncio
    async def test_sensor_intent(self) -> None:
        agent = SupervisorAgent(llm=_llm_returning("sensor"))
        state = _make_state(
            "is the rpm reading normal?",
            anomaly_flags=[
                {
                    "sensor": "rpm",
                    "method": "zscore",
                    "score": 4.0,
                    "value": 9000.0,
                    "expected_range": (700.0, 6500.0),
                    "timestamp": 1.0,
                }
            ],
        )
        result = await agent.execute(state)
        assert result["next_agent"] == "sensor"

    @pytest.mark.asyncio
    async def test_rul_intent(self) -> None:
        agent = SupervisorAgent(llm=_llm_returning("rul"))
        state = _make_state("show me the remaining useful life for the battery")
        result = await agent.execute(state)
        assert result["next_agent"] == "rul"

    @pytest.mark.asyncio
    async def test_rul_prefilter_bypasses_llm(self) -> None:
        llm = _llm_returning("knowledge")
        agent = SupervisorAgent(llm=llm)
        state = _make_state("battery health and RUL forecast")
        result = await agent.execute(state)
        assert result["next_agent"] == "rul"
        llm.complete.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_preserved_scan_route_bypasses_llm(self) -> None:
        llm = _llm_returning("knowledge")
        agent = SupervisorAgent(llm=llm)
        state = _make_state("scan request from bridge", next_agent="scan")
        result = await agent.execute(state)
        assert result["next_agent"] == "scan"
        llm.complete.assert_not_awaited()


# ── fallback behavior ────────────────────────────────────────────────


class TestFallback:
    @pytest.mark.asyncio
    async def test_gibberish_falls_back_to_knowledge(self) -> None:
        agent = SupervisorAgent(llm=_llm_returning("blarghhh"))
        state = _make_state("asdfqwerty")
        result = await agent.execute(state)
        assert result["next_agent"] == DEFAULT_INTENT == "knowledge"

    @pytest.mark.asyncio
    async def test_empty_llm_response_falls_back(self) -> None:
        agent = SupervisorAgent(llm=_llm_returning(""))
        state = _make_state("hi")
        result = await agent.execute(state)
        assert result["next_agent"] == "knowledge"

    @pytest.mark.asyncio
    async def test_llm_exception_falls_back(self) -> None:
        llm = AsyncMock()
        llm.complete = AsyncMock(side_effect=RuntimeError("network down"))
        agent = SupervisorAgent(llm=llm)
        state = _make_state("hello")
        result = await agent.execute(state)
        assert result["next_agent"] == "knowledge"
        assert result["audit_log"][-1]["outputs"]["error"] is not None

    @pytest.mark.asyncio
    async def test_llm_error_response_falls_back(self) -> None:
        llm = AsyncMock()
        llm.complete = AsyncMock(
            return_value=LLMResponse(
                text="all providers down",
                model="none",
                provider="fallback",
                is_error=True,
                error="ConnectionError",
            )
        )
        agent = SupervisorAgent(llm=llm)
        state = _make_state("hello")
        result = await agent.execute(state)
        assert result["next_agent"] == "knowledge"

    @pytest.mark.asyncio
    async def test_no_llm_falls_back_safely(self) -> None:
        agent = SupervisorAgent(llm=None)
        state = _make_state("anything")
        result = await agent.execute(state)
        assert result["next_agent"] == "knowledge"
        assert result["audit_log"][-1]["outputs"]["error"] == "no llm configured"


# ── parsing helpers ──────────────────────────────────────────────────


class TestParseIntent:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("diagnostic", "diagnostic"),
            ("DIAGNOSTIC", "diagnostic"),
            ("  scan  ", "scan"),
            ("scan.", "scan"),
            ("Intent: troubleshoot", "troubleshoot"),
            ("end\n", "end"),
            ("rul", "rul"),
            ("knowledge — because torque", "knowledge"),
            ("", "knowledge"),
            ("???", "knowledge"),
            ("supervisor", "knowledge"),  # not in valid intents
            ("12345", "knowledge"),
        ],
    )
    def test_parse_intent_cases(self, raw: str, expected: str) -> None:
        assert _parse_intent(raw) == expected


# ── audit + prompt shape ─────────────────────────────────────────────


class TestAuditAndPrompt:
    @pytest.mark.asyncio
    async def test_audit_entry_appended(self) -> None:
        agent = SupervisorAgent(llm=_llm_returning("diagnostic"))
        state = _make_state("why is the engine misfiring?")
        await agent.execute(state)
        entry = state["audit_log"][-1]
        assert entry["agent"] == "supervisor"
        assert entry["action"] == "route"
        assert entry["outputs"]["intent"] == "diagnostic"
        assert entry["outputs"]["next_agent"] == "diagnostic"
        assert "user_message" in entry["inputs"]
        assert "state_summary" in entry["inputs"]

    @pytest.mark.asyncio
    async def test_llm_called_with_max_tokens_10(self) -> None:
        llm = AsyncMock()
        llm.complete = AsyncMock(
            return_value=LLMResponse(text="diagnostic", model="qwen-plus", provider="qwen_cloud")
        )
        agent = SupervisorAgent(llm=llm)
        state = _make_state("why")
        await agent.execute(state)
        kwargs = llm.complete.await_args.kwargs
        assert kwargs["max_tokens"] == 10
        assert kwargs["temperature"] == 0.0

    @pytest.mark.asyncio
    async def test_prompt_contains_state_counts(self) -> None:
        llm = AsyncMock()
        llm.complete = AsyncMock(
            return_value=LLMResponse(text="diagnostic", model="qwen-plus", provider="qwen_cloud")
        )
        agent = SupervisorAgent(llm=llm)
        state = _make_state(
            "why",
            dtc_codes=[
                {"code": "P0301", "description": "x", "severity": "warning", "pending": False},
                {"code": "P0302", "description": "y", "severity": "warning", "pending": False},
            ],
            anomaly_flags=[
                {
                    "sensor": "rpm",
                    "method": "zscore",
                    "score": 4.0,
                    "value": 9000.0,
                    "expected_range": (700.0, 6500.0),
                    "timestamp": 1.0,
                }
            ],
        )
        await agent.execute(state)
        prompt = llm.complete.await_args.kwargs["messages"][0]["content"]
        assert "DTC count: 2" in prompt
        assert "Active anomalies: 1" in prompt
        assert 'why' in prompt

    def test_state_summary_with_repair_step(self) -> None:
        s = empty_state("s")
        s["repair_steps"] = [
            {"step_number": 1, "description": "...", "expected_outcome": "..."},
            {"step_number": 2, "description": "...", "expected_outcome": "..."},
        ]
        summary = _state_summary(s)
        assert summary["active_repair_step"] == 2

    def test_state_summary_empty_defaults(self) -> None:
        summary = _state_summary(empty_state("s"))
        assert summary["dtc_count"] == 0
        assert summary["anomaly_count"] == 0
        assert summary["diagnosis_count"] == 0
        assert summary["selected_part"] == "none"
        assert summary["active_repair_step"] == "none"

    def test_supervisor_prompt_template_has_required_fields(self) -> None:
        for field in (
            "{dtc_count}",
            "{anomaly_count}",
            "{diagnosis_count}",
            "{selected_part}",
            "{active_repair_step}",
            "{user_message}",
        ):
            assert field in SUPERVISOR_PROMPT
