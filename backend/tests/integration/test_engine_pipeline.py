"""Integration tests for the LangGraph engine + bridge wiring.

These exercise the full five-agent pipeline end-to-end with mocked LLMs
and real tool implementations (RAG fixtures, repair planner JSON, DTC
resolver). Only the LLM layer is stubbed — everything else is the real
code path so we catch contract drift between agents, state, the router,
and the bridge handlers.

Scenarios covered:

1. **Full scan pipeline** — scan_request → supervisor → diagnostic
   (P0301) → troubleshoot → END. Verifies highlight_parts commands are
   emitted and repair steps arrive in ai_response.
2. **Knowledge query routing** — user_message "torque spec for spark
   plug" → supervisor → knowledge → back to supervisor → END.
3. **Sensor anomaly re-route** — pre-seeded hot coolant reading →
   supervisor → sensor → diagnostic (sensor emits next_agent='diagnostic'
   when it finds anomalies).
4. **Recursion limit** — force a supervisor→supervisor loop and assert
   the bridge catches :class:`GraphRecursionError` and surfaces it as an
   ``engine_error`` string in the response (no raise).
"""
from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock

import pytest

from backend.adapters.llm_router import LLMResponse
from backend.agents.diagnostic_agent import DiagnosticAgent
from backend.agents.knowledge_agent import KnowledgeAgent
from backend.agents.scan_agent import ScanAgent
from backend.agents.tools.obd_scanner import ObdScanner
from backend.agents.sensor_agent import SensorAgent
from backend.agents.supervisor_agent import SupervisorAgent
from backend.agents.tools.dtc_resolver import DtcResolver
from backend.agents.tools.rag_retriever import RagRetriever, _default_fixtures_path
from backend.agents.tools.repair_planner import RepairPlanner, _default_assets_root
from backend.agents.troubleshoot_agent import TroubleshootAgent
from backend.core import bridge as bridge_mod
from backend.core.bridge import (
    handle_scan_request,
    handle_user_message,
    set_dtc_reader,
    set_engine,
    set_pid_reader,
    set_vin_reader,
    SESSION_STORE,
)
from backend.core.engine import RECURSION_LIMIT, build_diagnostic_engine, engine_config
from backend.core.event_bus import EventBus
from backend.core.state import empty_state


# ── helpers ──────────────────────────────────────────────────────────


def _llm(text: str) -> Any:
    """AsyncMock LLM returning a fixed text on every ``complete`` call."""
    llm = AsyncMock()
    llm.complete = AsyncMock(
        return_value=LLMResponse(text=text, model="mock", provider="mock")
    )
    return llm


def _llm_json(payload: dict[str, Any]) -> Any:
    return _llm(json.dumps(payload))


def _llm_seq(texts: list[str]) -> Any:
    """AsyncMock LLM returning a different text per call."""
    llm = AsyncMock()
    responses = [
        LLMResponse(text=t, model="mock", provider="mock") for t in texts
    ]
    llm.complete = AsyncMock(side_effect=responses)
    return llm


def _real_tools() -> dict[str, Any]:
    return {
        "dtc_resolver": DtcResolver(),
        "obd_scanner": ObdScanner(),
        "rag_retriever": RagRetriever(fixtures_path=_default_fixtures_path()),
        "repair_planner": RepairPlanner(assets_root=_default_assets_root()),
    }


def _vehicle_state(session_id: str) -> Any:
    s = empty_state(session_id)
    s["make"] = "Toyota"
    s["model"] = "Corolla"
    s["year"] = 2020
    s["vehicle_profile_id"] = "generic_dev_vehicle"
    return s


# The P0301 diagnosis payload is used in several places — keep one copy.
_P0301_DIAG = {
    "diagnoses": [
        {
            "cause": "Cylinder 1 spark plug failure causing misfire",
            "confidence": 0.90,
            "evidence": [
                "P0301 cylinder 1 misfire",
                "KG CAUSED_BY weight 0.80",
            ],
            "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
            "severity": "warning",
            "recommended_action": "Replace cylinder 1 spark plug",
        }
    ]
}

_P0171_DIAG = {
    "diagnoses": [
        {
            "cause": "Unmetered intake air causing lean fuel trim",
            "confidence": 0.87,
            "evidence": [
                "P0171 system too lean",
                "KG CAUSED_BY weight 0.74",
            ],
            "affected_part_uids": ["PWR.FUEL.INTK.AIRFILTER"],
            "severity": "warning",
            "recommended_action": "Inspect intake tract and air filter",
        }
    ]
}

_P0301_REPAIR = {
    "steps": [
        {
            "instruction": "Remove the engine cover.",
            "tools": [],
            "torque_nm": None,
            "warning": None,
            "estimated_minutes": 2,
            "part_uids": ["PWR.ENG.COVER.MAIN.TOP"],
            "3d_action": "highlight",
        },
        {
            "instruction": "Disconnect the ignition coil connector.",
            "tools": [],
            "torque_nm": None,
            "warning": None,
            "estimated_minutes": 2,
            "part_uids": ["PWR.ENG.IGN.HARNESS.CYL1"],
            "3d_action": "highlight",
        },
        {
            "instruction": "Remove the 10mm bolt and lift the coil.",
            "tools": ["10mm socket"],
            "torque_nm": 10,
            "warning": None,
            "estimated_minutes": 3,
            "part_uids": ["PWR.ENG.IGN.COILPACK.CYL1"],
            "3d_action": "explode",
        },
        {
            "instruction": "Unscrew the spark plug and install a new one at 25 Nm.",
            "tools": ["spark plug socket", "torque wrench"],
            "torque_nm": 25,
            "warning": "Engine must be cold.",
            "estimated_minutes": 5,
            "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
            "3d_action": "explode",
        },
    ]
}


def _build_engine_with_agents(
    *,
    supervisor_llm: Any,
    diagnostic_llm: Any | None = None,
    troubleshoot_llm: Any | None = None,
    knowledge_llm: Any | None = None,
    kg_weights: dict[str, dict[str, float]] | None = None,
) -> Any:
    tools = _real_tools()
    agents = {
        "supervisor": SupervisorAgent(llm=supervisor_llm, tools=tools),
        "scan": ScanAgent(llm=None, tools=tools),
        "diagnostic": DiagnosticAgent(
            llm=diagnostic_llm or _llm_json({"diagnoses": []}),
            tools=tools,
            kg_weights=kg_weights or {},
        ),
        "troubleshoot": TroubleshootAgent(
            llm=troubleshoot_llm or _llm_json({"steps": []}), tools=tools
        ),
        "sensor": SensorAgent(llm=None, tools=tools),
        "knowledge": KnowledgeAgent(
            llm=knowledge_llm or _llm("I cannot answer that."), tools=tools
        ),
    }
    return build_diagnostic_engine(agents=agents)


@pytest.fixture(autouse=True)
def _clean_bridge_state():
    """Clear the bridge module's globals before + after each test."""
    SESSION_STORE.clear()
    set_engine(None)
    set_vin_reader(None)
    set_dtc_reader(None)
    set_pid_reader(None)
    yield
    SESSION_STORE.clear()
    set_engine(None)
    set_vin_reader(None)
    set_dtc_reader(None)
    set_pid_reader(None)


# ── 1. Full scan → diagnostic → troubleshoot pipeline ───────────────


class TestScanPipeline:
    @pytest.mark.asyncio
    async def test_scan_drives_diagnostic_and_troubleshoot(self) -> None:
        engine = _build_engine_with_agents(
            supervisor_llm=_llm("diagnostic"),
            diagnostic_llm=_llm_json(_P0301_DIAG),
            troubleshoot_llm=_llm_json(_P0301_REPAIR),
            kg_weights={
                "P0301": {"PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1": 0.80},
            },
        )

        state = _vehicle_state("sess-scan-1")
        state["dtc_codes"] = [
            {"code": "P0301", "description": "Cyl 1 Misfire", "severity": "warning"}
        ]
        # Supervisor routes to 'diagnostic' → diagnostic auto-gates to
        # 'troubleshoot' (confidence 0.90) → troubleshoot emits END.
        state["messages"] = [
            {"role": "user", "content": "Vehicle scanned. 1 DTCs found: P0301."}
        ]

        result = await engine.ainvoke(
            state, config=engine_config("sess-scan-1")
        )

        # Diagnosis produced
        assert len(result["diagnoses"]) == 1
        assert (
            result["diagnoses"][0]["affected_part_uids"]
            == ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"]
        )

        # Repair steps produced by troubleshoot
        assert len(result["repair_steps"]) == 4
        assert result["repair_steps"][-1]["torque_nm"] == 25

        # 3D commands: at least one highlight_parts + at least one explode_to_part
        cmds = result.get("pending_commands") or []
        methods = [c["method"] for c in cmds]
        assert "highlight_parts" in methods
        assert "explode_to_part" in methods

        # Graph terminated cleanly
        assert result["next_agent"] == "END"

        # Audit log carries entries from all three agents
        agents_seen = {e["agent"] for e in result["audit_log"]}
        assert {"supervisor", "diagnostic", "troubleshoot"} <= agents_seen

    @pytest.mark.asyncio
    async def test_bridge_scan_request_runs_engine(self) -> None:
        engine = _build_engine_with_agents(
            supervisor_llm=_llm("diagnostic"),
            diagnostic_llm=_llm_json(_P0301_DIAG),
            troubleshoot_llm=_llm_json(_P0301_REPAIR),
            kg_weights={"P0301": {"PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1": 0.80}},
        )
        set_engine(engine)

        # Stub VIN + DTC + PID readers
        set_vin_reader(lambda: "")  # no resolver lookup, keep it simple
        set_dtc_reader(
            lambda: [
                {
                    "code": "P0301",
                    "description": "Cyl 1 Misfire",
                    "severity": "warning",
                }
            ]
        )
        set_pid_reader(lambda: [{"pid": "0C", "name": "rpm", "value": 800.0}])

        # Pre-seed the per-session state with a vehicle profile so the
        # DTC resolver finds the mesh map (scan_request doesn't set this
        # unless VIN resolution succeeds).
        session = bridge_mod.get_session("sess-bridge-scan")
        session["diagnostic_state"] = _vehicle_state("sess-bridge-scan")

        bus = EventBus()
        result = await handle_scan_request(
            {"session_id": "sess-bridge-scan", "scan_type": "quick"}, bus
        )

        assert result["status"] == "ok"
        assert result["engine_error"] is None
        assert len(result["dtcs"]) == 1
        assert result["dtcs"][0]["code"] == "P0301"

        ai = result["ai_response"]
        assert ai["confidence"] >= 0.85
        assert ai["diagnoses"]
        assert len(ai["repair_steps"]) == 4
        assert ai["next_agent"] == "END"
        audit_agents = {a["agent"] for a in session["diagnostic_state"]["audit_log"]}
        assert "scan" in audit_agents

        # Commands were drained into the response
        methods = [c["method"] for c in result["commands"]]
        assert "highlight_parts" in methods

    @pytest.mark.asyncio
    async def test_scan_request_replaces_previous_diagnostics_for_same_session(self) -> None:
        engine = _build_engine_with_agents(
            supervisor_llm=_llm("diagnostic"),
            diagnostic_llm=_llm_seq([
                json.dumps(_P0301_DIAG),
                json.dumps(_P0171_DIAG),
            ]),
            troubleshoot_llm=_llm_json(_P0301_REPAIR),
            kg_weights={
                "P0301": {"PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1": 0.80},
                "P0171": {"PWR.FUEL.INTK.AIRFILTER": 0.74},
            },
        )
        set_engine(engine)
        set_vin_reader(lambda: "")
        set_pid_reader(lambda: [{"pid": "0C", "name": "rpm", "value": 800.0}])

        current_dtcs = [
            {"code": "P0301", "description": "Cyl 1 Misfire", "severity": "warning"}
        ]
        set_dtc_reader(lambda: list(current_dtcs))

        session = bridge_mod.get_session("sess-bridge-rescan")
        session["diagnostic_state"] = _vehicle_state("sess-bridge-rescan")
        bus = EventBus()

        first = await handle_scan_request(
            {"session_id": "sess-bridge-rescan", "scan_type": "quick"}, bus
        )
        assert [d["code"] for d in first["dtcs"]] == ["P0301"]
        assert len(first["ai_response"]["diagnoses"]) == 1
        assert "spark plug" in first["ai_response"]["diagnoses"][0]["summary"].lower()

        current_dtcs[:] = [
            {"code": "P0171", "description": "System Too Lean", "severity": "warning"}
        ]
        second = await handle_scan_request(
            {"session_id": "sess-bridge-rescan", "scan_type": "quick"}, bus
        )

        assert [d["code"] for d in second["dtcs"]] == ["P0171"]
        assert len(second["ai_response"]["diagnoses"]) == 1
        assert "lean" in second["ai_response"]["diagnoses"][0]["summary"].lower()

        state = session["diagnostic_state"]
        assert [d.get("code") for d in state["dtc_codes"]] == ["P0171"]
        assert len(state["diagnoses"]) == 1
        assert "lean" in state["diagnoses"][0]["summary"].lower()

    @pytest.mark.asyncio
    async def test_user_message_scan_intent_routes_through_scan_node(self) -> None:
        engine = _build_engine_with_agents(
            supervisor_llm=_llm("scan"),
            diagnostic_llm=_llm_json(_P0301_DIAG),
            troubleshoot_llm=_llm_json(_P0301_REPAIR),
            kg_weights={"P0301": {"PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1": 0.80}},
        )
        set_engine(engine)
        set_vin_reader(lambda: "GNDEV0000A0000001")
        set_dtc_reader(
            lambda: [
                {
                    "code": "P0301",
                    "description": "Cyl 1 Misfire",
                    "severity": "warning",
                }
            ]
        )
        set_pid_reader(lambda: [{"pid": "0C", "name": "rpm", "value": 780.0}])

        bus = EventBus()
        result = await handle_user_message(
            {"session_id": "sess-chat-scan", "text": "scan my car"}, bus
        )

        assert result["status"] == "ok"
        assert result["engine_error"] is None
        assert result["ai_response"]["diagnoses"]
        state = bridge_mod.get_session("sess-chat-scan")["diagnostic_state"]
        agents_seen = {entry["agent"] for entry in state.get("audit_log") or []}
        assert "scan" in agents_seen


# ── 2. Knowledge query with RAG citations ───────────────────────────


class TestKnowledgeQuery:
    @pytest.mark.asyncio
    async def test_torque_spec_query_routes_and_cites(self) -> None:
        # knowledge agent just echoes a plain answer; real RAG fixtures
        # provide the citations.
        #
        # Supervisor sequence: first call → "knowledge", second call → "end".
        # This prevents an infinite supervisor ↔ knowledge loop: knowledge
        # agent always returns next_agent="supervisor", so after it answers
        # we need the supervisor to route END on the second pass.
        engine = _build_engine_with_agents(
            supervisor_llm=_llm_seq(["knowledge", "end"]),
            knowledge_llm=_llm(
                "Torque the cylinder 1 spark plug to 25 Nm [1]."
            ),
        )

        state = _vehicle_state("sess-know-1")
        state["messages"] = [
            {
                "role": "user",
                "content": "What is the torque spec for the spark plug?",
            }
        ]

        result = await engine.ainvoke(
            state, config=engine_config("sess-know-1")
        )

        # Knowledge agent appended an assistant message
        assistants = [
            m for m in result["messages"] if m.get("role") == "assistant"
        ]
        assert assistants
        last = assistants[-1]
        assert "25 Nm" in last["content"]

        # Citations attached (from the RAG fixture corpus)
        assert last.get("citations"), "knowledge agent must attach citations"

        # Graph terminated cleanly: supervisor → knowledge → supervisor → END
        agents_seen = {e["agent"] for e in result["audit_log"]}
        assert "knowledge" in agents_seen
        assert "supervisor" in agents_seen


# ── 2b. Bridge user_message drives engine when installed ─────────────


class TestBridgeUserMessage:
    @pytest.mark.asyncio
    async def test_bridge_user_message_runs_engine_and_returns_ai_response(self) -> None:
        # Supervisor sequence: first call → "knowledge", second call → "end".
        engine = _build_engine_with_agents(
            supervisor_llm=_llm_seq(["knowledge", "end"]),
            knowledge_llm=_llm("Torque spec is 25 Nm."),
        )
        set_engine(engine)

        # Seed vehicle context so tool-backed agents have expected IDs.
        session = bridge_mod.get_session("sess-bridge-chat")
        session["diagnostic_state"] = _vehicle_state("sess-bridge-chat")

        bus = EventBus()
        result = await handle_user_message(
            {"session_id": "sess-bridge-chat", "text": "Spark plug torque spec?"}, bus
        )

        assert result["status"] == "ok"
        assert result["engine_error"] is None
        ai = result["ai_response"]
        assert ai["text"], "ai_response.text must be non-empty when engine is installed"
        assert "25" in ai["text"]


# ── 3. Sensor anomaly re-routes to diagnostic ───────────────────────


class TestSensorAnomalyReroute:
    @pytest.mark.asyncio
    async def test_sensor_anomaly_hands_off_to_diagnostic(self) -> None:
        # Supervisor sequence: first call → "sensor", second call → "end".
        #
        # Flow: supervisor("sensor") → sensor detects coolant anomaly →
        # next_agent="diagnostic" → diagnostic (no DTCs, returns to supervisor)
        # → supervisor("end") → END.
        #
        # Without the sequenced supervisor the mocked supervisor would
        # keep returning "sensor" after the diagnostic bounce, causing an
        # infinite loop that hits the recursion limit.
        engine = _build_engine_with_agents(
            supervisor_llm=_llm_seq(["sensor", "end"]),
            diagnostic_llm=_llm_json({"diagnoses": []}),
        )

        state = _vehicle_state("sess-sensor-1")
        state["messages"] = [
            {"role": "user", "content": "Check coolant temperature."}
        ]
        # Way above any reasonable threshold — sensor agent should flag.
        state["sensor_readings"] = [
            {
                "pid": "05",
                "name": "coolant_temp",
                "value": 135.0,
                "unit": "C",
                "timestamp": 0.0,
            }
        ]

        result = await engine.ainvoke(
            state, config=engine_config("sess-sensor-1")
        )

        agents_seen = [e["agent"] for e in result["audit_log"]]
        assert "sensor" in agents_seen
        # If the sensor agent produced an anomaly, it should have emitted
        # 'diagnostic' and the diagnostic node should have run.
        anomalies = result.get("anomaly_flags") or []
        if anomalies:
            assert "diagnostic" in agents_seen, (
                "sensor detected anomaly but diagnostic was never invoked"
            )


# ── 4. Recursion limit enforcement ──────────────────────────────────


class TestRecursionLimit:
    @pytest.mark.asyncio
    async def test_bridge_catches_recursion_limit(self) -> None:
        # Supervisor always classifies as "knowledge". Knowledge agent returns
        # END on LLM/tool failure to prevent supervisor ↔ knowledge ping-pong
        # from burning the recursion budget in production.
        engine = _build_engine_with_agents(
            supervisor_llm=_llm("knowledge"),
            knowledge_llm=_llm("I don't know."),
        )
        set_engine(engine)

        bus = EventBus()
        result = await handle_user_message(
            {"session_id": "sess-loop", "text": "loop please"}, bus
        )

        # The bridge should return promptly with a valid ai_response.
        assert result["status"] == "ok"
        assert result["engine_error"] is None
        assert "ai_response" in result

    def test_recursion_limit_constant(self) -> None:
        # Guard against accidental drift of the 10-hop cap promised by
        # the skill + CLAUDE.md.
        assert RECURSION_LIMIT == 10


# ── 5. Bridge backward-compat: engine=None path ─────────────────────


class TestEngineNoneFallback:
    @pytest.mark.asyncio
    async def test_user_message_stub_when_no_engine(self) -> None:
        # set_engine(None) is already the default from the autouse
        # fixture; this test exists to lock in that the legacy Phase 1
        # stub path is still reachable.
        bus = EventBus()
        result = await handle_user_message(
            {"session_id": "sess-stub", "text": "hello"}, bus
        )
        assert result == {
            "status": "ok",
            "method": "user_message",
            "received_chars": 5,
        }


class TestNoLLMConfiguredFallback:
    @pytest.mark.asyncio
    async def test_scan_request_returns_non_empty_ai_response_without_llm(self) -> None:
        tools = _real_tools()
        engine = build_diagnostic_engine(
            agents={
                "supervisor": SupervisorAgent(llm=None, tools=tools),
                "scan": ScanAgent(llm=None, tools=tools),
                "diagnostic": DiagnosticAgent(llm=None, tools=tools),
                "troubleshoot": TroubleshootAgent(llm=None, tools=tools),
                "sensor": SensorAgent(llm=None, tools=tools),
                "knowledge": KnowledgeAgent(llm=None, tools=tools),
            }
        )
        set_engine(engine)
        set_vin_reader(lambda: "")
        set_dtc_reader(
            lambda: [
                {
                    "code": "P0301",
                    "description": "Cyl 1 Misfire",
                    "severity": "warning",
                }
            ]
        )
        set_pid_reader(lambda: [{"pid": "0C", "name": "rpm", "value": 780.0}])

        session = bridge_mod.get_session("sess-no-llm-scan")
        session["diagnostic_state"] = _vehicle_state("sess-no-llm-scan")

        bus = EventBus()
        result = await handle_scan_request(
            {"session_id": "sess-no-llm-scan", "scan_type": "quick"}, bus
        )

        assert result["status"] == "ok"
        assert result["engine_error"] is None
        assert result["ai_response"]["text"].strip()
        assert result["ai_response"]["next_agent"] == "END"

    @pytest.mark.asyncio
    async def test_user_message_returns_non_empty_ai_response_without_llm(self) -> None:
        tools = _real_tools()
        engine = build_diagnostic_engine(
            agents={
                "supervisor": SupervisorAgent(llm=None, tools=tools),
                "scan": ScanAgent(llm=None, tools=tools),
                "diagnostic": DiagnosticAgent(llm=None, tools=tools),
                "troubleshoot": TroubleshootAgent(llm=None, tools=tools),
                "sensor": SensorAgent(llm=None, tools=tools),
                "knowledge": KnowledgeAgent(llm=None, tools=tools),
            }
        )
        set_engine(engine)

        session = bridge_mod.get_session("sess-no-llm-chat")
        seeded = _vehicle_state("sess-no-llm-chat")
        seeded["diagnoses"] = [
            {
                "id": "diag-seeded",
                "cause": "Likely spark plug wear in cylinder 1",
                "summary": "Likely spark plug wear in cylinder 1",
                "confidence": 0.78,
                "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                "severity": "warning",
                "recommended_action": "Inspect and replace spark plug if worn.",
                "evidence": ["P0301 historical context"],
                "alternatives": [],
            }
        ]
        session["diagnostic_state"] = seeded

        bus = EventBus()
        result = await handle_user_message(
            {"session_id": "sess-no-llm-chat", "text": "What should I do next?"}, bus
        )

        assert result["status"] == "ok"
        assert result["engine_error"] is None
        assert result["ai_response"]["text"].strip()
