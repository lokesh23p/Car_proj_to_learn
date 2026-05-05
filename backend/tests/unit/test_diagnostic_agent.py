"""Unit tests for backend.agents.diagnostic_agent — pipeline + confidence gate."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from backend.adapters.llm_router import LLMResponse
from backend.agents.diagnostic_agent import (
    DIAGNOSTIC_PROMPT,
    DiagnosticAgent,
    GATE_AUTO,
    GATE_HUMAN,
    _build_safety_context,
    _extract_json_object,
    _filter_recent_anomalies,
    _format_anomaly_block,
)
from backend.agents.tools.dtc_resolver import DtcResolver, _default_assets_root
from backend.core.state import empty_state


# ── fixtures ─────────────────────────────────────────────────────────


@pytest.fixture
def assets_root() -> Path:
    return _default_assets_root()


@pytest.fixture
def resolver(assets_root: Path) -> DtcResolver:
    return DtcResolver(assets_root=assets_root)


def _llm_returning_json(payload: dict[str, Any]) -> Any:
    llm = AsyncMock()
    llm.complete = AsyncMock(
        return_value=LLMResponse(
            text=json.dumps(payload), model="qwen-plus", provider="qwen_cloud"
        )
    )
    return llm


def _llm_returning_text(text: str) -> Any:
    llm = AsyncMock()
    llm.complete = AsyncMock(
        return_value=LLMResponse(text=text, model="qwen-plus", provider="qwen_cloud")
    )
    return llm


def _state_with_dtcs(*codes: str) -> Any:
    s = empty_state("sess-diag")
    s["make"] = "Toyota"
    s["model"] = "Corolla"
    s["year"] = 2020
    s["vin"] = "JTDEPRAE1LJ012345"
    s["vehicle_profile_id"] = "generic_dev_vehicle"
    s["dtc_codes"] = [
        {"code": c, "description": "", "severity": "warning", "pending": False}
        for c in codes
    ]
    return s


# ── pipeline / scenarios ─────────────────────────────────────────────


class TestSingleDTCPipeline:
    @pytest.mark.asyncio
    async def test_p0301_single_dtc(self, resolver: DtcResolver) -> None:
        llm = _llm_returning_json(
            {
                "diagnoses": [
                    {
                        "cause": "Cylinder 1 spark plug failure",
                        "confidence": 0.82,
                        "evidence": ["P0301 misfire", "KG weight 0.78 for spark plug"],
                        "affected_part_uids": [
                            "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1",
                            "PWR.ENG.IGN.CYLHEAD.COIL.CYL1",
                        ],
                        "severity": "warning",
                        "recommended_action": "Replace cyl 1 spark plug",
                    }
                ]
            }
        )
        agent = DiagnosticAgent(
            llm=llm,
            tools={"dtc_resolver": resolver},
            kg_weights={
                "P0301": {
                    "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1": 0.78,
                    "PWR.ENG.IGN.CYLHEAD.COIL.CYL1": 0.55,
                }
            },
        )
        state = _state_with_dtcs("P0301")
        result = await agent.execute(state)

        diag = result["diagnoses"][0]
        assert diag["confidence"] == pytest.approx(0.82, abs=1e-6)
        assert "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1" in diag["affected_part_uids"]
        assert "PWR.ENG.IGN.CYLHEAD.COIL.CYL1" in diag["affected_part_uids"]
        # 0.82 is in the human-gate band
        assert result["next_agent"] == "waiting_human"

        cmds = result.get("pending_commands") or []
        methods = [c["method"] for c in cmds]
        assert "highlight_parts" in methods
        assert "focus_part" in methods
        assert "request_confirmation" in methods


class TestCoOccurrenceBoost:
    @pytest.mark.asyncio
    async def test_p0301_p0303_together_boosts_confidence(self, resolver: DtcResolver) -> None:
        # LLM returns base 0.78; co-occurrence should bump it past 0.85 → auto-act
        base_payload = {
            "diagnoses": [
                {
                    "cause": "Multiple cylinder misfire — likely ignition",
                    "confidence": 0.78,
                    "evidence": ["P0301", "P0303"],
                    "affected_part_uids": [
                        "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1",
                        "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL3",
                    ],
                    "severity": "warning",
                    "recommended_action": "Inspect ignition system",
                }
            ]
        }
        agent = DiagnosticAgent(
            llm=_llm_returning_json(base_payload),
            tools={"dtc_resolver": resolver},
        )

        # Single-DTC baseline for comparison
        single_state = _state_with_dtcs("P0301")
        single_result = await agent.execute(single_state)
        single_conf = single_result["diagnoses"][0]["confidence"]

        # Both DTCs together
        agent_for_pair = DiagnosticAgent(
            llm=_llm_returning_json(base_payload),
            tools={"dtc_resolver": resolver},
        )
        pair_state = _state_with_dtcs("P0301", "P0303")
        pair_result = await agent_for_pair.execute(pair_state)
        pair_conf = pair_result["diagnoses"][0]["confidence"]

        assert pair_conf > single_conf
        assert pair_conf == pytest.approx(0.88, abs=1e-6)
        assert pair_result["next_agent"] == "troubleshoot"
        assert any(
            "co-occurrence" in e
            for e in pair_result["diagnoses"][0]["evidence"]
        )

    @pytest.mark.asyncio
    async def test_no_boost_when_codes_unrelated(self, resolver: DtcResolver) -> None:
        base = {
            "diagnoses": [
                {
                    "cause": "x",
                    "confidence": 0.70,
                    "evidence": [],
                    "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                    "severity": "warning",
                    "recommended_action": "x",
                }
            ]
        }
        agent = DiagnosticAgent(
            llm=_llm_returning_json(base),
            tools={"dtc_resolver": resolver},
        )
        # P0301 (ignition) + P0442 (EVAP) — no shared co_occurs_with
        state = _state_with_dtcs("P0301", "P0442")
        result = await agent.execute(state)
        assert result["diagnoses"][0]["confidence"] == pytest.approx(0.70)


class TestUnknownDTCEscalates:
    @pytest.mark.asyncio
    async def test_unknown_dtc_low_confidence_escalates(self, resolver: DtcResolver) -> None:
        # Even though the LLM returns 0.40, gate should send to END
        agent = DiagnosticAgent(
            llm=_llm_returning_json(
                {
                    "diagnoses": [
                        {
                            "cause": "Unknown failure mode",
                            "confidence": 0.40,
                            "evidence": ["DTC not in map"],
                            "affected_part_uids": [],
                            "severity": "info",
                            "recommended_action": "Manual inspection",
                        }
                    ]
                }
            ),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("Z9999")
        result = await agent.execute(state)
        assert result["diagnoses"][0]["confidence"] < GATE_HUMAN
        assert result["next_agent"] == "END"

        cmds = result.get("pending_commands") or []
        assert any(c["method"] == "escalate_to_technician" for c in cmds)

    @pytest.mark.asyncio
    async def test_llm_failure_falls_back_and_escalates(self, resolver: DtcResolver) -> None:
        llm = AsyncMock()
        llm.complete = AsyncMock(side_effect=RuntimeError("network down"))
        agent = DiagnosticAgent(llm=llm, tools={"dtc_resolver": resolver})
        state = _state_with_dtcs("P0301")
        result = await agent.execute(state)
        # Fallback diagnosis is 0.30
        assert len(result["diagnoses"]) == 1
        assert result["diagnoses"][0]["confidence"] == pytest.approx(0.30)
        assert result["next_agent"] == "END"


# ── confidence gate ──────────────────────────────────────────────────


class TestConfidenceGate:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "confidence,expected_next,expected_command",
        [
            (0.95, "troubleshoot", None),
            (GATE_AUTO, "troubleshoot", None),
            (0.85, "troubleshoot", None),
            (0.84999, "waiting_human", "request_confirmation"),
            (0.75, "waiting_human", "request_confirmation"),
            (GATE_HUMAN, "waiting_human", "request_confirmation"),
            (0.50, "END", "escalate_to_technician"),
            (0.10, "END", "escalate_to_technician"),
        ],
    )
    async def test_gate_routes_at_each_threshold(
        self,
        resolver: DtcResolver,
        confidence: float,
        expected_next: str,
        expected_command: str | None,
    ) -> None:
        agent = DiagnosticAgent(
            llm=_llm_returning_json(
                {
                    "diagnoses": [
                        {
                            "cause": "test",
                            "confidence": confidence,
                            "evidence": [],
                            "affected_part_uids": [
                                "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"
                            ],
                            "severity": "warning",
                            "recommended_action": "test",
                        }
                    ]
                }
            ),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("P0301")
        result = await agent.execute(state)
        assert result["next_agent"] == expected_next
        if expected_command is not None:
            methods = [c["method"] for c in (result.get("pending_commands") or [])]
            assert expected_command in methods

    @pytest.mark.asyncio
    async def test_human_gate_emits_ui_ready_confirmation_payload(
        self, resolver: DtcResolver
    ) -> None:
        agent = DiagnosticAgent(
            llm=_llm_returning_json(
                {
                    "diagnoses": [
                        {
                            "cause": "Intake manifold gasket leak",
                            "confidence": 0.75,
                            "evidence": ["P0171"],
                            "affected_part_uids": ["PWR.ENG.INTAKE.GASKET.BANK1"],
                            "severity": "warning",
                            "recommended_action": "Run smoke test around intake manifold.",
                            "alternatives": [
                                {
                                    "label": "Vacuum hose split",
                                    "partUid": "PWR.ENG.INTAKE.HOSE.VAC",
                                    "confidence": 0.61,
                                    "description": "Possible leak at vacuum hose junction.",
                                }
                            ],
                        }
                    ]
                }
            ),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("P0171")
        result = await agent.execute(state)
        assert result["next_agent"] == "waiting_human"

        req = next(
            c for c in (result.get("pending_commands") or [])
            if c.get("method") == "request_confirmation"
        )
        params = req.get("params") or {}
        assert isinstance(params.get("request_id"), str) and params["request_id"]
        assert isinstance(params.get("question"), str) and params["question"]
        alternatives = params.get("alternatives")
        assert isinstance(alternatives, list) and len(alternatives) >= 1
        assert alternatives[0]["label"]


# ── audit + state hygiene ────────────────────────────────────────────


class TestAuditAndState:
    @pytest.mark.asyncio
    async def test_audit_entry_appended(self, resolver: DtcResolver) -> None:
        agent = DiagnosticAgent(
            llm=_llm_returning_json(
                {
                    "diagnoses": [
                        {
                            "cause": "x",
                            "confidence": 0.90,
                            "evidence": [],
                            "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                            "severity": "warning",
                            "recommended_action": "x",
                        }
                    ]
                }
            ),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("P0301")
        await agent.execute(state)
        entry = state["audit_log"][-1]
        assert entry["agent"] == "diagnostic"
        assert entry["action"] == "diagnose"
        assert entry["outputs"]["diagnosis_count"] == 1
        assert entry["outputs"]["gate_action"] == "auto"
        assert entry["outputs"]["max_confidence"] == 0.90

    @pytest.mark.asyncio
    async def test_diagnosis_gets_id(self, resolver: DtcResolver) -> None:
        agent = DiagnosticAgent(
            llm=_llm_returning_json(
                {
                    "diagnoses": [
                        {
                            "cause": "x",
                            "confidence": 0.9,
                            "evidence": [],
                            "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                            "severity": "warning",
                            "recommended_action": "x",
                        }
                    ]
                }
            ),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("P0301")
        await agent.execute(state)
        assert state["diagnoses"][0]["id"].startswith("diag-")

    @pytest.mark.asyncio
    async def test_no_dtcs_no_scanner_returns_to_supervisor(self) -> None:
        agent = DiagnosticAgent(llm=_llm_returning_json({"diagnoses": []}))
        state = empty_state("s")
        result = await agent.execute(state)
        assert result["next_agent"] == "supervisor"
        assert result["audit_log"][-1]["outputs"]["note"].startswith("no DTCs")

    # ── Issue 2: stale assistant message from prior agent turn ───────

    @pytest.mark.asyncio
    async def test_execute_appends_new_assistant_message(self, resolver: DtcResolver) -> None:
        """execute() must append a fresh assistant message so bridge text is not stale."""
        agent = DiagnosticAgent(
            llm=_llm_returning_json({
                "diagnoses": [{
                    "cause": "Spark plug fouled — cylinder 1 misfire",
                    "confidence": 0.90,
                    "evidence": ["P0301"],
                    "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                    "severity": "warning",
                    "recommended_action": "Replace spark plug",
                }]
            }),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("P0301")
        # Seed a stale assistant message as if the knowledge agent ran before us
        state.setdefault("messages", []).append(
            {"role": "assistant", "content": "I couldn't find this in the available manuals."}
        )
        messages_before = len(state["messages"])
        await agent.execute(state)

        messages = state.get("messages") or []
        assert len(messages) > messages_before, "execute() must append at least one new message"
        last = messages[-1]
        assert last["role"] == "assistant"
        assert "manual" not in last["content"].lower(), (
            "last assistant message must not be the stale knowledge-agent text"
        )
        assert last["content"].strip(), "assistant message content must be non-empty"

    @pytest.mark.asyncio
    async def test_execute_escalate_writes_non_stale_assistant_message(
        self, resolver: DtcResolver
    ) -> None:
        """Even on escalate path (conf < 0.65) the message must reflect the current turn."""
        agent = DiagnosticAgent(
            llm=_llm_returning_json({
                "diagnoses": [{
                    "cause": "Unknown failure",
                    "confidence": 0.30,
                    "evidence": [],
                    "affected_part_uids": [],
                    "severity": "info",
                    "recommended_action": "Manual inspection",
                }]
            }),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("Z9999")
        # Stale message from prior turn
        state.setdefault("messages", []).append(
            {"role": "assistant", "content": "Stale text from prior agent."}
        )
        await agent.execute(state)

        last = (state.get("messages") or [])[-1]
        assert last["role"] == "assistant"
        assert "stale text" not in last["content"].lower()
        assert last["content"].strip()

    @pytest.mark.asyncio
    async def test_obd_scanner_invoked_when_no_dtcs(self, resolver: DtcResolver) -> None:
        scanner = AsyncMock()
        scanner.run = AsyncMock(
            return_value={
                "ok": True,
                "dtcs": [
                    {"code": "P0301", "description": "misfire", "severity": "warning", "pending": False}
                ],
            }
        )
        agent = DiagnosticAgent(
            llm=_llm_returning_json(
                {
                    "diagnoses": [
                        {
                            "cause": "x",
                            "confidence": 0.9,
                            "evidence": [],
                            "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                            "severity": "warning",
                            "recommended_action": "x",
                        }
                    ]
                }
            ),
            tools={"dtc_resolver": resolver, "obd_scanner": scanner},
        )
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        result = await agent.execute(state)
        scanner.run.assert_awaited_once()
        assert result["dtc_codes"][0]["code"] == "P0301"
        assert result["next_agent"] == "troubleshoot"


# ── helpers ──────────────────────────────────────────────────────────


class TestHelpers:
    def test_diagnostic_prompt_has_required_placeholders(self) -> None:
        for field in (
            "{make}",
            "{model}",
            "{year}",
            "{vin}",
            "{dtc_block}",
            "{sensor_block}",
            "{kg_block}",
            "{anomaly_block}",
            "{selected_part_block}",
        ):
            assert field in DIAGNOSTIC_PROMPT

    def test_extract_json_object_plain(self) -> None:
        assert _extract_json_object('{"a": 1}') == {"a": 1}

    def test_extract_json_object_fenced(self) -> None:
        assert _extract_json_object("Here:\n```json\n{\"a\": 1}\n```") == {"a": 1}

    def test_extract_json_object_embedded(self) -> None:
        text = 'Sure! {"diagnoses": []} done.'
        assert _extract_json_object(text) == {"diagnoses": []}

    def test_extract_json_object_garbage_returns_none(self) -> None:
        assert _extract_json_object("not json at all") is None


class TestParseDiagnosesTolerance:
    def test_accepts_diagnosis_alias_and_camel_case_fields(self) -> None:
        agent = DiagnosticAgent()
        parsed = agent._parse_diagnoses(
            json.dumps(
                {
                    "diagnosis": [
                        {
                            "summary": "Coil pack failure",
                            "confidence": "0.74",
                            "reasoning": ["P0301", "KG 0.66"],
                            "affectedPartUids": ["PWR.ENG.IGN.CYLHEAD.COIL.CYL1"],
                            "severity": "warning",
                            "recommendedAction": "Replace coil pack",
                        }
                    ]
                }
            )
        )
        assert len(parsed) == 1
        assert parsed[0]["summary"] == "Coil pack failure"
        assert parsed[0]["confidence"] == pytest.approx(0.74, abs=1e-6)
        assert parsed[0]["affected_part_uids"] == ["PWR.ENG.IGN.CYLHEAD.COIL.CYL1"]
        assert parsed[0]["recommended_action"] == "Replace coil pack"

    def test_accepts_single_top_level_diagnosis_object(self) -> None:
        agent = DiagnosticAgent()
        parsed = agent._parse_diagnoses(
            json.dumps(
                {
                    "cause": "Spark plug fouled",
                    "confidence": 0.81,
                    "evidence": ["P0301"],
                    "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                    "severity": "warning",
                    "recommendation": "Replace spark plug",
                }
            )
        )
        assert len(parsed) == 1
        assert parsed[0]["summary"] == "Spark plug fouled"
        assert parsed[0]["recommended_action"] == "Replace spark plug"

    def test_parses_alternatives_from_llm(self) -> None:
        agent = DiagnosticAgent()
        parsed = agent._parse_diagnoses(
            json.dumps(
                {
                    "diagnoses": [
                        {
                            "cause": "Spark plug fouled",
                            "confidence": 0.81,
                            "evidence": ["P0301"],
                            "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                            "severity": "warning",
                            "recommended_action": "Replace spark plug",
                            "alternatives": [
                                {
                                    "label": "Coil pack failure",
                                    "partUid": "PWR.ENG.IGN.CYLHEAD.COIL.CYL1",
                                    "confidence": 0.45,
                                    "description": "Coil pack may be intermittently failing",
                                },
                                {
                                    "label": "Injector clog",
                                    "partUid": "PWR.ENG.FUEL.INJ.CYL1",
                                    "confidence": 0.30,
                                },
                            ],
                        }
                    ]
                }
            )
        )
        assert len(parsed) == 1
        alts = parsed[0]["alternatives"]
        assert len(alts) == 2
        assert alts[0]["label"] == "Coil pack failure"
        assert alts[0]["partUid"] == "PWR.ENG.IGN.CYLHEAD.COIL.CYL1"
        assert alts[0]["confidence"] == pytest.approx(0.45, abs=1e-6)
        assert alts[1]["partUid"] == "PWR.ENG.FUEL.INJ.CYL1"

    def test_alternatives_empty_when_llm_omits_field(self) -> None:
        agent = DiagnosticAgent()
        parsed = agent._parse_diagnoses(
            json.dumps(
                {
                    "diagnoses": [
                        {
                            "cause": "Spark plug fouled",
                            "confidence": 0.7,
                            "affected_part_uids": [],
                            "severity": "warning",
                            "recommended_action": "",
                        }
                    ]
                }
            )
        )
        assert parsed[0]["alternatives"] == []

    def test_alternatives_filters_invalid_entries(self) -> None:
        agent = DiagnosticAgent()
        parsed = agent._parse_diagnoses(
            json.dumps(
                {
                    "diagnoses": [
                        {
                            "cause": "Injector clog",
                            "confidence": 0.6,
                            "affected_part_uids": [],
                            "severity": "info",
                            "recommended_action": "",
                            "alternatives": [
                                "not a dict",
                                None,
                                {"confidence": 0.2},  # no label or cause — filtered out
                                {"label": "Valid alt", "partUid": "X.Y.Z", "confidence": 0.15},
                            ],
                        }
                    ]
                }
            )
        )
        alts = parsed[0]["alternatives"]
        assert len(alts) == 1
        assert alts[0]["label"] == "Valid alt"


# ── _format_anomaly_block ────────────────────────────────────────────


class TestFormatAnomalyBlock:
    """_format_anomaly_block must render PID identity for all three anomaly types.

    The sensor agent never writes a 'sensor' key — it writes 'pid' and 'name'.
    This test guards against the regression where a.get('sensor') produces None
    in the diagnostic LLM prompt, hiding which PID is anomalous.
    """

    # Exact shapes produced by sensor_agent.py for each detection method.
    _THRESHOLD = {
        "pid": "COOLANT_TEMP",
        "name": "coolant_temp",
        "type": "threshold",
        "method": "threshold",
        "severity": "critical",
        "value": 118.0,
        "threshold": 115.0,
        "band": "above_critical_high",
        "unit": "°C",
    }
    # Note: method="zscore" (no underscore), type="z_score" (with underscore).
    _ZSCORE = {
        "pid": "SHORT_FUEL_TRIM",
        "name": "short_fuel_trim",
        "type": "z_score",
        "method": "zscore",
        "severity": "high",
        "value": 12.5,
        "z_score": 4.2,
        "mean": 2.1,
        "std": 3.8,
        "score": 4.2,
    }
    _IFOREST = {
        "pid": "multivariate",
        "name": "multivariate_outlier",
        "type": "isolation_forest",
        "method": "isolation_forest",
        "severity": "high",
        "anomaly_score": 0.82,
        "score": 0.82,
        "n_samples": 250,
        "n_features": 5,
        "feature_pids": ["COOLANT_TEMP", "RPM", "SHORT_FUEL_TRIM", "LOAD", "MAP"],
    }

    def test_no_none_in_output_for_all_three_types(self) -> None:
        result = _format_anomaly_block([self._THRESHOLD, self._ZSCORE, self._IFOREST])
        assert "None" not in result, (
            f"'None' appeared in anomaly block — likely a.get('sensor') was used "
            f"instead of a.get('pid') or a.get('name').\nActual output:\n{result}"
        )

    def test_threshold_pid_name_rendered(self) -> None:
        result = _format_anomaly_block([self._THRESHOLD])
        assert "COOLANT_TEMP" in result
        assert "(threshold)" in result
        assert "severity=critical" in result
        assert "value=" in result
        assert "threshold=" in result

    def test_zscore_pid_name_and_stats_rendered(self) -> None:
        result = _format_anomaly_block([self._ZSCORE])
        assert "SHORT_FUEL_TRIM" in result
        # type label must be "z_score", not "zscore" (method key uses no underscore)
        assert "(z_score)" in result
        assert "severity=high" in result
        assert "z=" in result
        assert "mean=" in result
        assert "std=" in result

    def test_iforest_pid_and_anomaly_score_rendered(self) -> None:
        result = _format_anomaly_block([self._IFOREST])
        assert "multivariate" in result
        assert "(isolation_forest)" in result
        assert "severity=high" in result
        assert "anomaly_score=" in result

    def test_empty_list_returns_none_string(self) -> None:
        assert _format_anomaly_block([]) == "(none)"

    def test_all_three_lines_present(self) -> None:
        result = _format_anomaly_block([self._THRESHOLD, self._ZSCORE, self._IFOREST])
        lines = result.strip().splitlines()
        assert len(lines) == 3

    def test_filters_stale_anomalies_without_mutating_state(self) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        recent = [
            {
                **self._THRESHOLD,
                "pid": f"RECENT_{i}",
                "timestamp": (now - timedelta(seconds=10)).isoformat(),
            }
            for i in range(3)
        ]
        stale = [
            {
                **self._ZSCORE,
                "pid": f"STALE_{i}",
                "timestamp": (now - timedelta(minutes=5)).isoformat(),
            }
            for i in range(2)
        ]
        state = empty_state("s")
        state["anomaly_flags"] = recent + stale

        filtered = _filter_recent_anomalies(state["anomaly_flags"], now=now)
        result = _format_anomaly_block(filtered)

        assert len(filtered) == 3
        assert "RECENT_0" in result
        assert "RECENT_1" in result
        assert "RECENT_2" in result
        assert "STALE_0" not in result
        assert "STALE_1" not in result
        assert len(state["anomaly_flags"]) == 5

    def test_format_includes_age_indicator(self) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        result = _format_anomaly_block(
            [{**self._THRESHOLD, "timestamp": (now - timedelta(seconds=15)).isoformat()}],
            now=now,
        )
        assert "[15s ago]" in result

    def test_format_includes_uppercase_trend(self) -> None:
        result = _format_anomaly_block([{**self._THRESHOLD, "trend": "rising"}])
        assert "trend=RISING" in result


# ── safety_context building ──────────────────────────────────────────


class TestBuildSafetyContext:
    """_build_safety_context must extract critical anomalies into human-readable warnings."""

    _COOLANT_RISING = {
        "pid": "COOLANT_TEMP",
        "name": "coolant_temp",
        "type": "threshold",
        "severity": "critical",
        "value": 118.0,
        "threshold": 115.0,
        "trend": "rising",
    }
    _RPM_STABLE = {
        "pid": "RPM",
        "name": "rpm",
        "type": "threshold",
        "severity": "critical",
        "value": 7500.0,
        "threshold": 7000.0,
        "trend": "stable",
    }
    _FUEL_WARNING = {
        "pid": "FUEL_PRESSURE",
        "name": "fuel_pressure",
        "type": "threshold",
        "severity": "warning",
        "value": 55.0,
        "threshold": 58.0,
        "trend": "rising",
    }
    _BATTERY_CRITICAL_NO_TREND = {
        "pid": "BATTERY_VOLTAGE",
        "name": "battery_voltage",
        "type": "threshold",
        "severity": "critical",
        "value": 10.2,
        "threshold": 11.5,
    }

    def test_empty_anomalies_returns_empty_list(self) -> None:
        assert _build_safety_context([]) == []

    def test_only_warning_severity_anomalies_returns_empty_list(self) -> None:
        result = _build_safety_context([self._FUEL_WARNING])
        assert result == [], "warning-severity anomalies must not appear in safety_context"

    def test_critical_rising_produces_critical_rising_string(self) -> None:
        result = _build_safety_context([self._COOLANT_RISING])
        assert len(result) == 1
        msg = result[0]
        assert "CRITICAL" in msg
        assert "RISING" in msg
        assert "118.0" in msg

    def test_critical_rising_uses_coolant_safety_action(self) -> None:
        result = _build_safety_context([self._COOLANT_RISING])
        assert any("Turn off engine immediately" in s for s in result)

    def test_critical_non_rising_produces_warning_with_threshold(self) -> None:
        result = _build_safety_context([self._RPM_STABLE])
        assert len(result) == 1
        msg = result[0]
        assert "WARNING" in msg
        assert "critical threshold" in msg
        assert "7000.0" in msg

    def test_critical_non_rising_uses_rpm_safety_action(self) -> None:
        result = _build_safety_context([self._RPM_STABLE])
        assert any("Do not rev engine" in s for s in result)

    def test_critical_no_trend_treated_as_non_rising(self) -> None:
        result = _build_safety_context([self._BATTERY_CRITICAL_NO_TREND])
        assert len(result) == 1
        assert "CRITICAL" not in result[0] or "RISING" not in result[0]
        assert "WARNING" in result[0] or "battery_voltage" in result[0].lower()

    def test_critical_no_trend_uses_battery_safety_action(self) -> None:
        result = _build_safety_context([self._BATTERY_CRITICAL_NO_TREND])
        assert any("electrical short" in s for s in result)

    def test_multiple_critical_anomalies_all_included(self) -> None:
        result = _build_safety_context([self._COOLANT_RISING, self._RPM_STABLE])
        assert len(result) == 2

    def test_warning_anomaly_mixed_with_critical_excludes_warning(self) -> None:
        result = _build_safety_context([self._COOLANT_RISING, self._FUEL_WARNING])
        assert len(result) == 1
        assert any("COOLANT_TEMP" in s for s in result)
        assert not any("FUEL_PRESSURE" in s for s in result)

    def test_unknown_pid_uses_default_action(self) -> None:
        anomaly = {
            "pid": "ODD_SENSOR_XYZ",
            "name": "odd_sensor_xyz",
            "type": "threshold",
            "severity": "critical",
            "value": 999.0,
            "threshold": 100.0,
            "trend": "stable",
        }
        result = _build_safety_context([anomaly])
        assert len(result) == 1
        assert any("caution" in s.lower() or "abnormal" in s.lower() for s in result)


class TestSafetyContextAttachedToDiagnoses:
    """DiagnosticAgent.execute() must stamp safety_context onto every diagnosis."""

    @pytest.mark.asyncio
    async def test_no_anomalies_gives_empty_safety_context(
        self, resolver: DtcResolver
    ) -> None:
        agent = DiagnosticAgent(
            llm=_llm_returning_json({
                "diagnoses": [{
                    "cause": "Spark plug fouled",
                    "confidence": 0.9,
                    "evidence": [],
                    "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                    "severity": "warning",
                    "recommended_action": "Replace spark plug",
                }]
            }),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("P0301")
        result = await agent.execute(state)
        for diag in result["diagnoses"]:
            assert diag.get("safety_context") == []

    @pytest.mark.asyncio
    async def test_critical_rising_anomaly_attached_to_diagnosis(
        self, resolver: DtcResolver
    ) -> None:
        agent = DiagnosticAgent(
            llm=_llm_returning_json({
                "diagnoses": [{
                    "cause": "Overheating condition",
                    "confidence": 0.9,
                    "evidence": [],
                    "affected_part_uids": ["PWR.ENG.COOL.THERMOSTAT"],
                    "severity": "critical",
                    "recommended_action": "Check cooling system",
                }]
            }),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("P0217")
        state["anomaly_flags"] = [{
            "pid": "COOLANT_TEMP",
            "name": "coolant_temp",
            "type": "threshold",
            "severity": "critical",
            "value": 118.0,
            "threshold": 115.0,
            "trend": "rising",
        }]
        result = await agent.execute(state)
        safety = result["diagnoses"][0].get("safety_context", [])
        assert len(safety) >= 1
        assert any("CRITICAL" in s and "RISING" in s for s in safety)
        assert any("Turn off engine" in s for s in safety)

    @pytest.mark.asyncio
    async def test_warning_anomaly_not_in_safety_context(
        self, resolver: DtcResolver
    ) -> None:
        agent = DiagnosticAgent(
            llm=_llm_returning_json({
                "diagnoses": [{
                    "cause": "Fuel pressure low",
                    "confidence": 0.9,
                    "evidence": [],
                    "affected_part_uids": ["PWR.ENG.FUEL.INJ.CYL1"],
                    "severity": "warning",
                    "recommended_action": "Check fuel pressure",
                }]
            }),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("P0087")
        state["anomaly_flags"] = [{
            "pid": "FUEL_PRESSURE",
            "name": "fuel_pressure",
            "severity": "warning",
            "value": 55.0,
            "threshold": 58.0,
            "trend": "rising",
        }]
        result = await agent.execute(state)
        for diag in result["diagnoses"]:
            assert diag.get("safety_context") == []

    @pytest.mark.asyncio
    async def test_safety_context_same_on_all_diagnoses(
        self, resolver: DtcResolver
    ) -> None:
        agent = DiagnosticAgent(
            llm=_llm_returning_json({
                "diagnoses": [
                    {
                        "cause": "Primary cause",
                        "confidence": 0.9,
                        "evidence": [],
                        "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                        "severity": "warning",
                        "recommended_action": "Inspect spark plug",
                    },
                    {
                        "cause": "Secondary cause",
                        "confidence": 0.6,
                        "evidence": [],
                        "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.COIL.CYL1"],
                        "severity": "warning",
                        "recommended_action": "Inspect coil",
                    },
                ]
            }),
            tools={"dtc_resolver": resolver},
        )
        state = _state_with_dtcs("P0301")
        state["anomaly_flags"] = [{
            "pid": "COOLANT_TEMP",
            "name": "coolant_temp",
            "severity": "critical",
            "value": 118.0,
            "threshold": 115.0,
            "trend": "rising",
        }]
        result = await agent.execute(state)
        contexts = [d.get("safety_context") for d in result["diagnoses"]]
        assert all(c == contexts[0] for c in contexts), (
            "All diagnoses must share the same safety_context"
        )
