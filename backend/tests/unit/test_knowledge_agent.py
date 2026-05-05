"""Unit tests for backend.agents.knowledge_agent and rag_retriever."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from backend.adapters.llm_router import LLMResponse
from backend.agents.knowledge_agent import (
    KNOWLEDGE_MAX_TOKENS,
    KNOWLEDGE_PROMPT,
    KNOWLEDGE_TEMPERATURE,
    NO_MATCH_ANSWER,
    KnowledgeAgent,
    _classify_query_type,
    _extract_component_hint,
    _format_telemetry_context,
)
from backend.agents.tools.rag_retriever import (
    RagRetriever,
    _default_fixtures_path,
    _reciprocal_rank_fusion,
)
from backend.core.state import empty_state


# ── fixtures ─────────────────────────────────────────────────────────


@pytest.fixture
def retriever() -> RagRetriever:
    return RagRetriever(fixtures_path=_default_fixtures_path())


def _llm_returning_text(text: str) -> Any:
    llm = AsyncMock()
    llm.complete = AsyncMock(
        return_value=LLMResponse(text=text, model="qwen-plus", provider="qwen_cloud")
    )
    return llm


def _state_with_question(question: str) -> Any:
    s = empty_state("sess-know")
    s["make"] = "Toyota"
    s["model"] = "Corolla"
    s["year"] = 2020
    s["vehicle_profile_id"] = "generic_dev_vehicle"
    s["messages"] = [{"role": "user", "content": question}]
    return s


# ── RagRetriever ─────────────────────────────────────────────────────


class TestRagRetriever:
    def test_fixtures_file_exists(self) -> None:
        path = _default_fixtures_path()
        assert path.exists(), f"rag fixtures not found at {path}"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "text_chunks" in data
        assert "generic_dev_vehicle" in data["text_chunks"]

    def test_search_manual_returns_ranked_hits(self, retriever: RagRetriever) -> None:
        hits = retriever.search_manual(
            "spark plug torque spec", "generic_dev_vehicle", top_k=5
        )
        assert len(hits) >= 1
        top = hits[0]
        assert "spark plug" in top.get("text", "").lower()
        assert top["source"].endswith(".pdf")
        assert isinstance(top["page"], int)

    def test_search_manual_no_match_returns_empty(
        self, retriever: RagRetriever
    ) -> None:
        hits = retriever.search_manual(
            "quantum entanglement warp drive", "generic_dev_vehicle"
        )
        assert hits == []

    def test_search_diagram_finds_wiring(self, retriever: RagRetriever) -> None:
        hits = retriever.search_diagram(
            "ignition wiring diagram", "generic_dev_vehicle", top_k=2
        )
        assert len(hits) >= 1
        assert any("wiring" in h.get("caption", "").lower() for h in hits)

    def test_get_torque_specs_filters_by_component(
        self, retriever: RagRetriever
    ) -> None:
        specs = retriever.get_torque_specs("spark plug", "generic_dev_vehicle")
        assert len(specs) == 1
        assert specs[0]["torque_nm"] == 25
        assert specs[0]["part_uid"].startswith("PWR.ENG.IGN")

    def test_get_torque_specs_unknown_component(
        self, retriever: RagRetriever
    ) -> None:
        assert retriever.get_torque_specs("flux capacitor", "generic_dev_vehicle") == []

    def test_hybrid_search_applies_rrf(self, retriever: RagRetriever) -> None:
        hits = retriever.hybrid_search(
            "spark plug torque", "generic_dev_vehicle", top_k=5
        )
        assert len(hits) >= 1
        assert "rrf_score" in hits[0]
        assert hits[0]["rrf_score"] > 0
        # RRF ordering should be stable descending
        scores = [h["rrf_score"] for h in hits]
        assert scores == sorted(scores, reverse=True)

    @pytest.mark.asyncio
    async def test_run_dispatches_text(self, retriever: RagRetriever) -> None:
        out = await retriever.run(
            {"query": "spark plug", "vehicle": "generic_dev_vehicle", "kind": "text"}
        )
        assert out["ok"] is True
        assert len(out["results"]) >= 1

    @pytest.mark.asyncio
    async def test_run_missing_params(self, retriever: RagRetriever) -> None:
        out = await retriever.run({"query": "spark plug"})
        assert out["ok"] is False
        assert "missing param" in out["error"]

    def test_reciprocal_rank_fusion_math(self) -> None:
        a = [{"id": "x"}, {"id": "y"}, {"id": "z"}]
        b = [{"id": "y"}, {"id": "x"}]
        fused = _reciprocal_rank_fusion([a, b], k=60)
        ids = [d["id"] for d in fused]
        # y appears at rank 0 of b and rank 1 of a → sum 1/61 + 1/62
        # x appears at rank 0 of a and rank 1 of b → sum 1/61 + 1/62 (tie)
        # z appears only at rank 2 of a → 1/63
        assert ids[-1] == "z"
        assert set(ids[:2]) == {"x", "y"}


# ── _classify_query_type ─────────────────────────────────────────────


class TestClassify:
    @pytest.mark.parametrize(
        "question,expected",
        [
            ("What's the spark plug torque spec?", "specification"),
            ("How do I replace the oil filter?", "procedure"),
            ("Show me the ignition wiring diagram", "wiring"),
            ("What does P0301 mean?", "general"),
            ("pinout for the MAF connector", "wiring"),
            ("Brake caliper bolt torque in Nm", "specification"),
        ],
    )
    def test_classify(self, question: str, expected: str) -> None:
        assert _classify_query_type(question) == expected

    def test_extract_component_hint_spark_plug(self) -> None:
        assert _extract_component_hint("what's the spark plug torque?") == "spark plug"

    def test_extract_component_hint_fallback(self) -> None:
        hint = _extract_component_hint("torque for alternator bracket please")
        assert "alternator" in hint


# ── KnowledgeAgent — end-to-end pipeline ─────────────────────────────


class TestKnowledgeAgentSpec:
    @pytest.mark.asyncio
    async def test_spark_plug_torque_spec(self, retriever: RagRetriever) -> None:
        llm = _llm_returning_text(
            "The spark plug torque spec is 25 Nm (18 lb-ft) per [3] p.42."
        )
        agent = KnowledgeAgent(llm=llm, tools={"rag_retriever": retriever})
        state = _state_with_question("What's the spark plug torque spec?")
        result = await agent.execute(state)

        # Answer stored as assistant message
        msg = result["messages"][-1]
        assert msg["role"] == "assistant"
        assert "25 Nm" in msg["content"]
        assert msg["agent"] == "knowledge"

        # Citations attached
        citations = msg["citations"]
        assert len(citations) >= 1
        # Torque-spec citation should include the torque source page (42)
        assert any(c.get("page") == 42 for c in citations)

        # Routing returns to supervisor
        assert result["next_agent"] == "supervisor"

        # Audit entry recorded counts
        entry = result["audit_log"][-1]
        assert entry["agent"] == "knowledge"
        assert entry["outputs"]["torque_hits"] == 1
        assert entry["outputs"]["citation_count"] >= 1

        # 3D focus_part command emitted for the resolved part
        cmds = result.get("pending_commands") or []
        focus_cmds = [c for c in cmds if c["method"] == "focus_part"]
        assert len(focus_cmds) == 1
        assert focus_cmds[0]["params"]["part_uid"].startswith("PWR.ENG.IGN")

        call_args = llm.complete.call_args
        assert call_args.kwargs["max_tokens"] == KNOWLEDGE_MAX_TOKENS == 1200
        assert call_args.kwargs["temperature"] == KNOWLEDGE_TEMPERATURE == 1.0


class TestKnowledgeAgentWiring:
    @pytest.mark.asyncio
    async def test_wiring_diagram_request(self, retriever: RagRetriever) -> None:
        llm = _llm_returning_text(
            "See the ignition coil wiring diagram on [1] p.45."
        )
        agent = KnowledgeAgent(llm=llm, tools={"rag_retriever": retriever})
        state = _state_with_question("Show me the ignition wiring diagram")
        result = await agent.execute(state)

        msg = result["messages"][-1]
        assert "wiring" in msg["content"].lower() or "p.45" in msg["content"]

        # At least one diagram citation
        diagram_citations = [c for c in msg["citations"] if c.get("kind") == "diagram"]
        assert len(diagram_citations) >= 1

        entry = result["audit_log"][-1]
        assert entry["outputs"]["diagram_hits"] >= 1
        assert entry["inputs"]["query_type"] == "wiring"


class TestKnowledgeAgentNoMatch:
    @pytest.mark.asyncio
    async def test_no_relevant_docs_routes_to_END_not_supervisor(
        self, retriever: RagRetriever
    ) -> None:
        """When retrieval returns [] silently, route to END.
        Returning to supervisor causes an infinite supervisor ↔ knowledge
        ping-pong: the supervisor re-classifies the same message as 'knowledge'
        every time because it has no memory of already having tried this agent."""
        llm = _llm_returning_text("(should not be called)")
        agent = KnowledgeAgent(llm=llm, tools={"rag_retriever": retriever})
        state = _state_with_question("Explain quantum entanglement warp drive")
        result = await agent.execute(state)

        msg = result["messages"][-1]
        assert msg["content"] == NO_MATCH_ANSWER
        assert msg["citations"] == []

        # LLM must NOT be called — retrieval was empty
        llm.complete.assert_not_called()

        entry = result["audit_log"][-1]
        assert entry["outputs"]["text_hits"] == 0
        assert entry["outputs"]["citation_count"] == 0
        # llm_error must be set so the routing formula picks END
        assert entry["outputs"]["llm_error"] == "no_references_found"
        assert result["next_agent"] == "END"

    @pytest.mark.asyncio
    async def test_no_messages_routes_to_END(self, retriever: RagRetriever) -> None:
        """No user message → route to END (not supervisor).
        Bouncing to supervisor when there is no question to answer would cause
        a supervisor ↔ knowledge loop whenever DEFAULT_INTENT='knowledge' fires."""
        agent = KnowledgeAgent(
            llm=_llm_returning_text("x"), tools={"rag_retriever": retriever}
        )
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        result = await agent.execute(state)
        assert result["next_agent"] == "END"
        assert result["audit_log"][-1]["outputs"]["note"].startswith("no user message")


# ── LLM fallbacks ────────────────────────────────────────────────────


class TestKnowledgeAgentLLMFailure:
    @pytest.mark.asyncio
    async def test_llm_exception_still_produces_citations(
        self, retriever: RagRetriever
    ) -> None:
        llm = AsyncMock()
        llm.complete = AsyncMock(side_effect=RuntimeError("network down"))
        agent = KnowledgeAgent(llm=llm, tools={"rag_retriever": retriever})
        state = _state_with_question("What's the spark plug torque spec?")
        result = await agent.execute(state)

        msg = result["messages"][-1]
        assert "Fallback mode" in msg["content"]
        assert "25" in msg["content"] or "reference snippet" in msg["content"].lower()
        assert msg["citations"]
        entry = result["audit_log"][-1]
        assert entry["outputs"]["llm_error"] is not None


# ── RAG-disabled LLM fallback ────────────────────────────────────────


class TestKnowledgeAgentRagDisabled:
    @pytest.mark.asyncio
    async def test_rag_disabled_calls_llm_not_static_message(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When AUTODIAG_DISABLE_RAG=1, the LLM is called and its response is used
        instead of the static NO_MATCH_ANSWER string. Routes to END to avoid
        supervisor ↔ knowledge ping-pong."""
        monkeypatch.setenv("AUTODIAG_DISABLE_RAG", "1")
        llm_reply = "P0301 is a cylinder 1 misfire. Check spark plug and ignition coil."
        llm = _llm_returning_text(llm_reply)
        agent = KnowledgeAgent(llm=llm, tools={})
        state = _state_with_question("What does P0301 mean?")
        result = await agent.execute(state)

        msg = result["messages"][-1]
        assert msg["role"] == "assistant"
        assert msg["content"] == llm_reply
        assert msg["content"] != NO_MATCH_ANSWER
        llm.complete.assert_called_once()
        call_args = llm.complete.call_args
        assert call_args.kwargs["max_tokens"] == KNOWLEDGE_MAX_TOKENS == 1200
        assert call_args.kwargs["temperature"] == KNOWLEDGE_TEMPERATURE == 1.0
        assert result["next_agent"] == "END"

    @pytest.mark.asyncio
    async def test_rag_disabled_injects_dtc_telemetry(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When AUTODIAG_DISABLE_RAG=1 and state has DTCs, the system message
        sent to the LLM must contain the DTC code."""
        monkeypatch.setenv("AUTODIAG_DISABLE_RAG", "1")
        llm = _llm_returning_text("Cylinder 1 misfire means the combustion is incomplete.")
        agent = KnowledgeAgent(llm=llm, tools={})
        state = _state_with_question("explain my fault code")
        state["dtc_codes"] = [
            {"code": "P0301", "description": "Cylinder 1 misfire", "severity": "critical", "pending": False}
        ]
        await agent.execute(state)

        call_args = llm.complete.call_args
        messages = call_args.kwargs.get("messages") or call_args.args[0]
        system_msg = next(m for m in messages if m["role"] == "system")
        assert "P0301" in system_msg["content"]
        assert "Cylinder 1 misfire" in system_msg["content"]
        assert "at most 6 concise checks" in system_msg["content"]
        assert "Stop after the checklist" in system_msg["content"]
        assert "Do not claim manual citations" in system_msg["content"]

    @pytest.mark.asyncio
    async def test_rag_disabled_no_llm_returns_fallback(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When AUTODIAG_DISABLE_RAG=1 but no LLM is configured, still return
        NO_MATCH_ANSWER (not an exception)."""
        monkeypatch.setenv("AUTODIAG_DISABLE_RAG", "1")
        agent = KnowledgeAgent(llm=None, tools={})
        state = _state_with_question("What does P0301 mean?")
        result = await agent.execute(state)

        msg = result["messages"][-1]
        assert msg["content"] == NO_MATCH_ANSWER
        assert result["next_agent"] == "END"


# ── _format_telemetry_context ─────────────────────────────────────────


class TestFormatTelemetryContext:
    def test_empty_state_returns_empty_string(self) -> None:
        state = empty_state("s")
        assert _format_telemetry_context(state) == ""

    def test_vehicle_identity(self) -> None:
        state = empty_state("s")
        state["make"] = "Toyota"
        state["model"] = "Corolla"
        state["year"] = 2020
        ctx = _format_telemetry_context(state)
        assert "Toyota" in ctx and "Corolla" in ctx and "2020" in ctx

    def test_dtcs_included(self) -> None:
        state = empty_state("s")
        state["dtc_codes"] = [
            {"code": "P0420", "description": "Catalyst efficiency", "severity": "warning", "pending": False}
        ]
        ctx = _format_telemetry_context(state)
        assert "P0420" in ctx and "Catalyst efficiency" in ctx

    def test_sensors_included(self) -> None:
        state = empty_state("s")
        state["sensor_readings"] = [{"pid": "0C", "name": "rpm", "value": 850.0, "unit": "RPM", "timestamp": 0.0}]
        ctx = _format_telemetry_context(state)
        assert "rpm" in ctx and "850" in ctx


# ── prompt sanity ────────────────────────────────────────────────────


class TestPrompt:
    def test_knowledge_prompt_has_required_placeholders(self) -> None:
        for field in (
            "{make}",
            "{model}",
            "{year}",
            "{vehicle_profile_id}",
            "{question}",
            "{query_type}",
            "{references_block}",
        ):
            assert field in KNOWLEDGE_PROMPT
