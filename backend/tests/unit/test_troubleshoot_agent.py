"""Unit tests for backend.agents.troubleshoot_agent and repair_planner."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from backend.adapters.llm_router import LLMResponse
from backend.agents.tools.part_validation import PartValidation
from backend.agents.tools.rag_retriever import RagRetriever, _default_fixtures_path
from backend.agents.tools.repair_planner import (
    RepairPlanner,
    _default_assets_root,
)
from backend.agents.troubleshoot_agent import (
    RUNTIME_TROUBLESHOOT_PROMPT,
    TROUBLESHOOT_PROMPT,
    TroubleshootAgent,
    classify_repair_problem,
    _format_telemetry_context,
)
from backend.core.state import empty_state


# ── fixtures ─────────────────────────────────────────────────────────


@pytest.fixture
def planner() -> RepairPlanner:
    return RepairPlanner(assets_root=_default_assets_root())


@pytest.fixture
def retriever() -> RagRetriever:
    return RagRetriever(fixtures_path=_default_fixtures_path())


def _llm_returning_json(payload: dict[str, Any]) -> Any:
    llm = AsyncMock()
    llm.complete = AsyncMock(
        return_value=LLMResponse(
            text=json.dumps(payload), model="qwen-plus", provider="qwen_cloud"
        )
    )
    return llm


def _state_with_diagnosis(
    *,
    affected_parts: list[str] | None = None,
    selected_part: str | None = None,
) -> Any:
    s = empty_state("sess-trouble")
    s["make"] = "Toyota"
    s["model"] = "Corolla"
    s["year"] = 2020
    s["vehicle_profile_id"] = "generic_dev_vehicle"
    s["diagnoses"] = [
        {
            "id": "diag-deadbeef",
            "cause": "Cylinder 1 spark plug failure",
            "confidence": 0.88,
            "severity": "warning",
            "recommended_action": "Replace cylinder 1 spark plug",
            "affected_part_uids": affected_parts
            or ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
            "evidence": ["P0301 misfire"],
            "alternatives": [],
        }
    ]
    if selected_part:
        s["selected_part_uid"] = selected_part
    return s


# ── RepairPlanner ────────────────────────────────────────────────────


class TestRepairPlanner:
    def test_exact_sequence_match_for_coil(self, planner: RepairPlanner) -> None:
        result = planner.plan(
            "PWR.ENG.IGN.CYLHEAD.COIL.CYL1", "generic_dev_vehicle"
        )
        assert result["ok"] is True
        assert result["match_type"] == "exact"
        assert result["sequence_key"] == "ignition_coil_cyl1"
        assert len(result["steps"]) >= 3

    def test_trailing_segment_match_for_spark_plug(
        self, planner: RepairPlanner
    ) -> None:
        # dtc_mesh_map uses ...CYLHEAD.SPARKPLUG.CYL1; sequence uses ...IGN.SPARKPLUG.CYL1
        result = planner.plan(
            "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1", "generic_dev_vehicle"
        )
        assert result["ok"] is True
        assert result["sequence_key"] == "spark_plug_cyl1"
        assert result["match_type"] in ("trailing_segment", "exact")
        assert len(result["steps"]) == 4
        # Step 1 touches the engine cover
        assert "PWR.ENG.COVER.MAIN.TOP" in result["steps"][0]["part_uids"]

    def test_no_sequence_for_unknown_part(self, planner: RepairPlanner) -> None:
        result = planner.plan("PWR.ENG.ZZZ.UNKNOWN", "generic_dev_vehicle")
        assert result["ok"] is False
        assert "no matching sequence" in result["reason"]

    def test_missing_vehicle_returns_error(self, tmp_path: Path) -> None:
        p = RepairPlanner(assets_root=tmp_path)
        result = p.plan("PWR.ENG.IGN.SPARKPLUG.CYL1", "no_such_vehicle")
        assert result["ok"] is False
        assert "not found" in result["reason"]

    @pytest.mark.asyncio
    async def test_run_dispatches(self, planner: RepairPlanner) -> None:
        out = await planner.run(
            {
                "part_uid": "PWR.ENG.IGN.CYLHEAD.COIL.CYL1",
                "vehicle_profile_id": "generic_dev_vehicle",
            }
        )
        assert out["ok"] is True

    @pytest.mark.asyncio
    async def test_run_missing_params(self, planner: RepairPlanner) -> None:
        out = await planner.run({"part_uid": "PWR.ENG.IGN.SPARKPLUG.CYL1"})
        assert out["ok"] is False
        assert "missing param" in out["error"]


# ── TroubleshootAgent — happy path ───────────────────────────────────


def _llm_spark_plug_steps() -> Any:
    """LLM response mirroring the disassembly JSON, step 4 = explode."""
    return _llm_returning_json(
        {
            "steps": [
                {
                    "instruction": "Remove the plastic engine cover by lifting straight up from the four rubber grommet mounts.",
                    "tools": [],
                    "torque_nm": None,
                    "warning": "Pull straight up to avoid breaking the grommet posts.",
                    "estimated_minutes": 2,
                    "part_uids": ["PWR.ENG.COVER.MAIN.TOP"],
                    "3d_action": "highlight",
                },
                {
                    "instruction": "Disconnect the cylinder 1 ignition coil electrical connector.",
                    "tools": [],
                    "torque_nm": None,
                    "warning": "Grasp the connector body only.",
                    "estimated_minutes": 2,
                    "part_uids": ["PWR.ENG.IGN.HARNESS.CYL1"],
                    "3d_action": "highlight",
                },
                {
                    "instruction": "Remove the 10mm bolt and lift the ignition coil out of the spark plug well.",
                    "tools": ["10mm socket", "1/4\" ratchet"],
                    "torque_nm": 10,
                    "warning": "Twist gently if stuck — never pry.",
                    "estimated_minutes": 3,
                    "part_uids": ["PWR.ENG.IGN.COILPACK.CYL1"],
                    "3d_action": "explode",
                },
                {
                    "instruction": "Unscrew the spark plug, install a new one, torque to 25 Nm.",
                    "tools": ["spark plug socket (16mm thin-wall)", "torque wrench (5-50 Nm)"],
                    "torque_nm": 25,
                    "warning": "Engine must be cold.",
                    "estimated_minutes": 5,
                    "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
                    "3d_action": "explode",
                },
            ]
        }
    )


class TestTroubleshootAgentHappyPath:
    @pytest.mark.asyncio
    async def test_p0301_generates_spark_plug_steps(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        agent = TroubleshootAgent(
            llm=_llm_spark_plug_steps(),
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = _state_with_diagnosis()
        result = await agent.execute(state)

        steps = result["repair_steps"]
        assert len(steps) == 4
        assert steps[0]["index"] == 1
        assert steps[-1]["index"] == 4
        assert "engine cover" in steps[0]["instruction"].lower()
        assert steps[-1]["torque_nm"] == 25

        # Audit recorded planner match
        entry = result["audit_log"][-1]
        assert entry["agent"] == "troubleshoot"
        assert entry["outputs"]["plan_source"] == "sequence"
        assert entry["outputs"]["step_count"] == 4
        assert result["next_agent"] == "END"

    @pytest.mark.asyncio
    async def test_step1_emits_highlight_parts_for_engine_cover(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        agent = TroubleshootAgent(
            llm=_llm_spark_plug_steps(),
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = _state_with_diagnosis()
        result = await agent.execute(state)

        cmds = result["pending_commands"]
        step1_highlights = [
            c
            for c in cmds
            if c["method"] == "highlight_parts"
            and c["params"].get("step_index") == 1
        ]
        assert len(step1_highlights) == 1
        assert "PWR.ENG.COVER.MAIN.TOP" in step1_highlights[0]["params"]["part_uids"]

    @pytest.mark.asyncio
    async def test_initial_commands_target_step1_only(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        agent = TroubleshootAgent(
            llm=_llm_spark_plug_steps(),
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = _state_with_diagnosis()
        result = await agent.execute(state)

        cmds = result["pending_commands"]
        explode_cmds = [c for c in cmds if c["method"] == "explode_to_part"]
        assert len(explode_cmds) == 0

    def test_queue_step_commands_skips_explode_for_non_explode_action(self) -> None:
        state = empty_state("sess-step-cmds-1")
        step = {
            "index": 1,
            "instruction": "Inspect harness",
            "part_uids": ["PWR.ENG.IGN.HARNESS.CYL1"],
            "3d_action": "focus",
            "motion": [
                {
                    "part_uid": "PWR.ENG.IGN.HARNESS.CYL1",
                    "removal_axis": [0.0, 1.0, 0.0],
                    "explosion_distance": 0.05,
                }
            ],
        }
        TroubleshootAgent.queue_step_commands(state, step)
        methods = [c["method"] for c in state["pending_commands"]]
        assert "explode_to_part" not in methods
        assert "highlight_parts" in methods
        assert "focus_part" in methods

    def test_queue_step_commands_emits_explode_only_with_motion(self) -> None:
        state = empty_state("sess-step-cmds-2")
        step = {
            "index": 2,
            "instruction": "Remove coil",
            "part_uids": ["PWR.ENG.IGN.CYLHEAD.COIL.CYL1"],
            "3d_action": "explode",
            "motion": [
                {
                    "part_uid": "PWR.ENG.IGN.CYLHEAD.COIL.CYL1",
                    "removal_axis": [0.0, 1.0, 0.0],
                    "explosion_distance": 0.18,
                }
            ],
        }
        TroubleshootAgent.queue_step_commands(state, step)
        explode = [c for c in state["pending_commands"] if c["method"] == "explode_to_part"]
        assert len(explode) == 1
        assert explode[0]["params"]["up_to_step"] == 2

    def test_queue_step_commands_explode_without_motion_is_blocked(self) -> None:
        state = empty_state("sess-step-cmds-3")
        step = {
            "index": 1,
            "instruction": "Remove cover",
            "part_uids": ["PWR.ENG.COVER.MAIN.TOP"],
            "3d_action": "explode",
            "motion": [],
        }
        TroubleshootAgent.queue_step_commands(state, step)
        methods = [c["method"] for c in state["pending_commands"]]
        assert "explode_to_part" not in methods
        assert "highlight_parts" in methods
        assert "focus_part" in methods


# ── Fallback: no sequence → generic LLM/manual plan ─────────────────


class TestTroubleshootFallback:
    @pytest.mark.asyncio
    async def test_no_sequence_uses_llm_generic_steps(
        self, retriever: RagRetriever
    ) -> None:
        # Planner that always misses
        empty_planner = RepairPlanner(assets_root=Path("/nonexistent_path_xyz"))
        llm = _llm_returning_json(
            {
                "steps": [
                    {
                        "instruction": "Inspect the O2 sensor wiring harness for damage.",
                        "tools": ["multimeter"],
                        "torque_nm": None,
                        "warning": "Ignition off.",
                        "estimated_minutes": 5,
                        "part_uids": ["PWR.ENG.SENSING.O2.WIRING.B1S1"],
                        "3d_action": "focus",
                    },
                    {
                        "instruction": "Replace the sensor if the harness is intact.",
                        "tools": ["22mm O2 sensor socket"],
                        "torque_nm": 44,
                        "warning": "Do not get anti-seize on the element.",
                        "estimated_minutes": 20,
                        "part_uids": ["PWR.ENG.SENSING.O2.B1S1"],
                        "3d_action": "explode",
                    },
                ]
            }
        )
        agent = TroubleshootAgent(
            llm=llm,
            tools={"repair_planner": empty_planner, "rag_retriever": retriever},
        )
        state = empty_state("s")
        state["make"] = "Toyota"
        state["model"] = "Corolla"
        state["year"] = 2020
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["diagnoses"] = [
            {
                "id": "diag-o2",
                "cause": "Upstream O2 sensor degraded",
                "confidence": 0.72,
                "severity": "warning",
                "recommended_action": "Replace upstream O2 sensor",
                "affected_part_uids": ["PWR.ENG.SENSING.O2.B1S1"],
                "evidence": [],
                "alternatives": [],
            }
        ]

        result = await agent.execute(state)
        steps = result["repair_steps"]
        assert len(steps) == 2
        assert steps[1]["torque_nm"] == 44

        entry = result["audit_log"][-1]
        assert entry["outputs"]["plan_source"] == "llm_generic"

    @pytest.mark.asyncio
    async def test_no_diagnosis_with_dtcs_routes_to_diagnostic(
        self, planner: RepairPlanner
    ) -> None:
        """Precondition not met: DTCs present but no diagnoses yet.
        Must route to diagnostic — not supervisor — to avoid the infinite
        supervisor ↔ troubleshoot ping-pong driven by the rule-based pre-filter."""
        agent = TroubleshootAgent(
            llm=_llm_returning_json({"steps": []}),
            tools={"repair_planner": planner},
        )
        state = empty_state("s")
        state["dtc_codes"] = [
            {
                "code": "P0301",
                "description": "Cylinder 1 misfire detected",
                "severity": "warning",
                "pending": False,
            }
        ]
        result = await agent.execute(state)
        assert result["next_agent"] == "diagnostic"
        assert result["audit_log"][-1]["outputs"]["note"].startswith("no diagnosis")

    @pytest.mark.asyncio
    async def test_no_diagnosis_no_dtcs_routes_to_END(
        self, planner: RepairPlanner
    ) -> None:
        """Precondition not met: no diagnoses AND no DTCs.
        Nothing for any downstream agent to act on — route to END."""
        agent = TroubleshootAgent(
            llm=_llm_returning_json({"steps": []}),
            tools={"repair_planner": planner},
        )
        state = empty_state("s")
        result = await agent.execute(state)
        assert result["next_agent"] == "END"
        assert result["repair_steps"] == [] or "repair_steps" not in result
        assert result["audit_log"][-1]["outputs"]["note"].startswith("no diagnosis")

    @pytest.mark.asyncio
    async def test_llm_failure_synthesizes_from_sequence(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        llm = AsyncMock()
        llm.complete = AsyncMock(side_effect=RuntimeError("network down"))
        agent = TroubleshootAgent(
            llm=llm,
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = _state_with_diagnosis()
        result = await agent.execute(state)

        # Falls back to the raw JSON sequence
        steps = result["repair_steps"]
        assert len(steps) == 4
        assert "engine cover" in steps[0]["instruction"].lower()
        entry = result["audit_log"][-1]
        assert entry["outputs"]["llm_error"] is not None

    @pytest.mark.asyncio
    async def test_llm_failure_appends_telemetry_verification_step(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        llm = AsyncMock()
        llm.complete = AsyncMock(side_effect=RuntimeError("network down"))
        agent = TroubleshootAgent(
            llm=llm,
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = _state_with_diagnosis()
        state["dtc_codes"] = [{"code": "P0301", "description": "Cylinder 1 misfire"}]
        state["sensor_readings"] = [
            {"pid": "05", "name": "coolant_temp", "value": 118.0, "unit": "C"}
        ]
        state["anomaly_flags"] = [
            {
                "pid": "05",
                "name": "coolant_temp",
                "type": "threshold",
                "severity": "critical",
                "value": 118.0,
                "threshold": 115.0,
                "trend": "rising",
            }
        ]

        result = await agent.execute(state)

        verify_step = result["repair_steps"][-1]
        assert "Verify live telemetry" in verify_step["instruction"]
        assert "coolant_temp" in verify_step["instruction"]
        assert "P0301" in verify_step["instruction"]
        assert verify_step["tools"] == ["scan tool"]

    @pytest.mark.asyncio
    async def test_llm_failure_does_not_append_verification_for_normal_readings_only(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        llm = AsyncMock()
        llm.complete = AsyncMock(side_effect=RuntimeError("network down"))
        agent = TroubleshootAgent(
            llm=llm,
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = _state_with_diagnosis()
        state["sensor_readings"] = [
            {"pid": "05", "name": "coolant_temp", "value": 88.0, "unit": "C"}
        ]

        result = await agent.execute(state)

        assert not any(
            "Verify live telemetry" in step["instruction"]
            for step in result["repair_steps"]
        )


# ── Step outcome feedback ────────────────────────────────────────────


class TestStepOutcome:
    def _seeded_state(self) -> Any:
        state = _state_with_diagnosis()
        state["repair_steps"] = [
            {
                "index": 1,
                "instruction": "Remove cover",
                "part_uids": ["PWR.ENG.COVER.MAIN.TOP"],
                "tools": [],
                "torque_nm": None,
                "warning": None,
                "estimated_minutes": 2,
                "3d_action": "highlight",
                "outcome": None,
            },
            {
                "index": 2,
                "instruction": "Unscrew plug",
                "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
                "tools": [],
                "torque_nm": 25,
                "warning": None,
                "estimated_minutes": 5,
                "3d_action": "explode",
                "outcome": None,
            },
        ]
        return state

    def test_pass_outcome_updates_step(self) -> None:
        state = self._seeded_state()
        TroubleshootAgent.record_step_outcome(state, 1, "pass")
        assert state["repair_steps"][0]["outcome"] == "pass"
        # No feedback entry for a pass
        assert not state.get("feedback_history")

    def test_fail_outcome_records_correction(self) -> None:
        state = self._seeded_state()
        TroubleshootAgent.record_step_outcome(
            state, 2, "fail", details="bolt stripped in head"
        )
        assert state["repair_steps"][1]["outcome"] == "fail"
        assert state["repair_steps"][1]["outcome_details"] == "bolt stripped in head"
        feedback = state["feedback_history"]
        assert len(feedback) == 1
        assert feedback[0]["diagnosis_id"] == "diag-deadbeef"
        assert feedback[0]["rating"] == 1
        assert "stripped" in feedback[0]["correction"]
        assert feedback[0]["step_index"] == 2

    def test_skip_with_reason_logs_feedback(self) -> None:
        state = self._seeded_state()
        TroubleshootAgent.record_step_outcome(
            state, 1, "skip", details="already done last visit"
        )
        assert state["repair_steps"][0]["outcome"] == "skip"
        assert len(state["feedback_history"]) == 1
        assert state["feedback_history"][0]["rating"] == 3

    def test_invalid_outcome_raises(self) -> None:
        state = self._seeded_state()
        with pytest.raises(ValueError, match="invalid step outcome"):
            TroubleshootAgent.record_step_outcome(state, 1, "maybe")

    def test_missing_step_raises(self) -> None:
        state = self._seeded_state()
        with pytest.raises(ValueError, match="not found"):
            TroubleshootAgent.record_step_outcome(state, 99, "pass")

    def test_outcome_appends_audit(self) -> None:
        state = self._seeded_state()
        TroubleshootAgent.record_step_outcome(state, 1, "pass")
        entry = state["audit_log"][-1]
        assert entry["agent"] == "troubleshoot"
        assert entry["action"] == "record_step_outcome"
        assert entry["inputs"]["outcome"] == "pass"


class TestRepairReplan:
    def _seeded_state(self) -> Any:
        state = _state_with_diagnosis()
        state["repair_steps"] = [
            {
                "index": 1,
                "instruction": "Remove engine cover",
                "part_uids": ["PWR.ENG.COVER.MAIN.TOP"],
                "tools": ["ratchet"],
                "torque_nm": None,
                "warning": None,
                "estimated_minutes": 2,
                "3d_action": "highlight",
                "outcome": "pass",
                "motion": [],
            },
            {
                "index": 2,
                "instruction": "Remove cylinder 1 spark plug",
                "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
                "tools": ["spark plug socket"],
                "torque_nm": 25,
                "warning": None,
                "estimated_minutes": 5,
                "3d_action": "explode",
                "outcome": "fail",
                "outcome_details": "bolt stripped in head",
                "motion": [],
            },
            {
                "index": 3,
                "instruction": "Install new spark plug",
                "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
                "tools": ["torque wrench"],
                "torque_nm": 25,
                "warning": None,
                "estimated_minutes": 4,
                "3d_action": "highlight",
                "outcome": None,
                "motion": [],
            },
        ]
        return state

    def test_classifies_stripped_fastener_problem(self) -> None:
        assert classify_repair_problem("bolt stripped in head") == "fastener_problem"

    @pytest.mark.asyncio
    async def test_replan_preserves_completed_and_failed_step(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AUTODIAG_DISABLE_RAG", "1")
        llm = _llm_returning_json(
            {
                "steps": [
                    {
                        "instruction": "Stabilize the stripped fastener before continuing",
                        "tools": ["extractor set"],
                        "torque_nm": None,
                        "warning": "Stop if the head is damaged.",
                        "estimated_minutes": 8,
                        "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
                        "3d_action": "focus",
                    },
                    {
                        "instruction": "Install new spark plug after thread inspection",
                        "tools": ["torque wrench"],
                        "torque_nm": 25,
                        "warning": None,
                        "estimated_minutes": 5,
                        "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
                        "3d_action": "highlight",
                    },
                ]
            }
        )
        state = self._seeded_state()
        agent = TroubleshootAgent(llm=llm)

        result = await agent.replan_after_step_failure(
            state,
            step_index=2,
            details="bolt stripped in head",
        )

        assert result["status"] == "updated_workflow"
        assert result["issue_type"] == "fastener_problem"
        steps = state["repair_steps"]
        assert [step["index"] for step in steps] == [1, 2, 3, 4]
        assert steps[0]["instruction"] == "Remove engine cover"
        assert steps[0]["outcome"] == "pass"
        assert steps[1]["outcome"] == "fail"
        assert steps[1]["blocked"] is True
        assert steps[1]["outcome_details"] == "bolt stripped in head"
        assert steps[2]["replanned_from_step"] == 2
        assert steps[2]["replan_reason"] == "fastener_problem"
        assert "Stabilize" in steps[2]["instruction"]
        assert state["repair_replans"][-1]["issue_type"] == "fastener_problem"
        assert state["pending_commands"], "first recovery step should drive the 3D view"

    @pytest.mark.asyncio
    async def test_possible_wrong_diagnosis_pauses_without_replacing_steps(self) -> None:
        state = self._seeded_state()
        original = list(state["repair_steps"])
        agent = TroubleshootAgent(llm=_llm_returning_json({"steps": []}))

        result = await agent.replan_after_step_failure(
            state,
            step_index=2,
            details="wrong part, this vehicle does not have this component",
        )

        assert result["status"] == "needs_human_review"
        assert result["issue_type"] == "possible_wrong_diagnosis"
        assert state["repair_steps"] == original


# ── prompt sanity ────────────────────────────────────────────────────


class TestPrompt:
    def test_prompt_has_required_placeholders(self) -> None:
        for field in (
            "{make}",
            "{model}",
            "{year}",
            "{vehicle_profile_id}",
            "{cause}",
            "{severity}",
            "{affected_parts}",
            "{sequence_block}",
            "{manual_block}",
            "{max_steps}",
            "{safety_block}",
            "{telemetry_block}",
        ):
            assert field in TROUBLESHOOT_PROMPT

    def test_runtime_prompt_has_telemetry_placeholder(self) -> None:
        assert "{telemetry_block}" in RUNTIME_TROUBLESHOOT_PROMPT


class TestTelemetryContext:
    def test_no_readings_or_anomalies_returns_none(self) -> None:
        state = empty_state("sess-telemetry-empty")

        assert _format_telemetry_context(state) == "(none)"

    def test_live_readings_render_pid_name_value_and_unit(self) -> None:
        state = empty_state("sess-telemetry-readings")
        state["sensor_readings"] = [
            {"pid": "0C", "name": "rpm", "value": 720.0, "unit": "rpm"},
            {"pid": "05", "name": "coolant_temp", "value": 88.5, "unit": "C"},
        ]

        result = _format_telemetry_context(state)

        assert "Live sensor readings:" in result
        assert "rpm [0C] = 720.0 rpm" in result
        assert "coolant_temp [05] = 88.5 C" in result

    def test_recent_anomalies_render_severity_method_value_threshold_and_trend(self) -> None:
        state = empty_state("sess-telemetry-anomalies")
        state["anomaly_flags"] = [
            {
                "pid": "05",
                "name": "coolant_temp",
                "type": "threshold",
                "severity": "critical",
                "value": 118.0,
                "threshold": 115.0,
                "trend": "rising",
            }
        ]

        result = _format_telemetry_context(state)

        assert "Active anomaly flags:" in result
        assert "coolant_temp [05] threshold severity=critical" in result
        assert "value=118.0" in result
        assert "threshold=115.0" in result
        assert "trend=rising" in result

    def test_stale_anomalies_are_excluded(self) -> None:
        state = empty_state("sess-telemetry-stale")
        state["anomaly_flags"] = [
            {
                "pid": "05",
                "name": "coolant_temp",
                "type": "threshold",
                "severity": "critical",
                "value": 118.0,
                "timestamp": "2000-01-01T00:00:00",
            }
        ]

        assert _format_telemetry_context(state) == "(none)"

    @pytest.mark.asyncio
    async def test_llm_prompt_includes_telemetry_context(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        llm = _llm_spark_plug_steps()
        agent = TroubleshootAgent(
            llm=llm,
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = _state_with_diagnosis()
        state["sensor_readings"] = [
            {"pid": "05", "name": "coolant_temp", "value": 118.0, "unit": "C"}
        ]
        state["anomaly_flags"] = [
            {
                "pid": "05",
                "name": "coolant_temp",
                "type": "threshold",
                "severity": "critical",
                "value": 118.0,
                "threshold": 115.0,
                "trend": "rising",
            }
        ]

        await agent.execute(state)

        prompt = llm.complete.await_args.kwargs["messages"][0]["content"]
        assert "## Telemetry context" in prompt
        assert "coolant_temp [05] = 118.0 C" in prompt
        assert "coolant_temp [05] threshold severity=critical" in prompt


# ── safety context → Step 0 ──────────────────────────────────────────


class TestSafetyContextInTroubleshoot:
    """Diagnosis.safety_context must produce a Step 0 prepended before repair steps."""

    _SAFETY_MSG = (
        "CRITICAL: COOLANT_TEMP is at 118.0 and RISING. "
        "Turn off engine immediately to prevent overheating damage"
    )

    def _state_with_safety_context(self, safety_context: list[str]) -> Any:
        s = _state_with_diagnosis()
        s["diagnoses"][0]["safety_context"] = safety_context
        return s

    @pytest.mark.asyncio
    async def test_no_step_0_when_safety_context_empty(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        """Empty safety_context → steps start at index 1, no is_safety_step flag."""
        agent = TroubleshootAgent(
            llm=_llm_spark_plug_steps(),
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = self._state_with_safety_context([])
        result = await agent.execute(state)

        steps = result["repair_steps"]
        assert steps[0]["index"] == 1
        assert not any(s.get("is_safety_step") for s in steps)

    @pytest.mark.asyncio
    async def test_step_0_prepended_when_safety_context_present(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        """Non-empty safety_context → Step 0 with is_safety_step=True prepended."""
        agent = TroubleshootAgent(
            llm=_llm_spark_plug_steps(),
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = self._state_with_safety_context([self._SAFETY_MSG])
        result = await agent.execute(state)

        steps = result["repair_steps"]
        assert steps[0]["index"] == 0, "Safety step must have index 0"
        assert steps[0].get("is_safety_step") is True
        assert self._SAFETY_MSG in steps[0]["instruction"]

    @pytest.mark.asyncio
    async def test_step_0_has_warning_flag(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        """Step 0 must have a non-empty warning field."""
        agent = TroubleshootAgent(
            llm=_llm_spark_plug_steps(),
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = self._state_with_safety_context([self._SAFETY_MSG])
        result = await agent.execute(state)

        safety_step = result["repair_steps"][0]
        assert safety_step.get("warning"), "Safety step must have a non-empty warning"

    @pytest.mark.asyncio
    async def test_regular_steps_retain_1_based_indices_with_safety_context(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        """Regular steps keep 1-based indices even when Step 0 is prepended."""
        agent = TroubleshootAgent(
            llm=_llm_spark_plug_steps(),
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = self._state_with_safety_context([self._SAFETY_MSG])
        result = await agent.execute(state)

        regular = [s for s in result["repair_steps"] if not s.get("is_safety_step")]
        assert regular[0]["index"] == 1
        assert regular[-1]["index"] == len(regular)

    @pytest.mark.asyncio
    async def test_step_0_emits_highlight_command_at_step_index_0(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        """Step 0 must emit a highlight_parts command with step_index=0."""
        agent = TroubleshootAgent(
            llm=_llm_spark_plug_steps(),
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = self._state_with_safety_context([self._SAFETY_MSG])
        result = await agent.execute(state)

        cmds = result["pending_commands"]
        safety_highlights = [
            c for c in cmds
            if c["method"] == "highlight_parts"
            and c["params"].get("step_index") == 0
        ]
        assert len(safety_highlights) >= 1

    @pytest.mark.asyncio
    async def test_missing_safety_context_key_treated_as_empty(
        self, planner: RepairPlanner, retriever: RagRetriever
    ) -> None:
        """Diagnosis without safety_context key must not produce a Step 0 (backward compat)."""
        agent = TroubleshootAgent(
            llm=_llm_spark_plug_steps(),
            tools={"repair_planner": planner, "rag_retriever": retriever},
        )
        state = _state_with_diagnosis()  # no safety_context key set at all
        result = await agent.execute(state)

        steps = result["repair_steps"]
        assert steps[0]["index"] == 1
        assert not any(s.get("is_safety_step") for s in steps)


# ── queue_step_commands validation gate ──────────────────────────────


class TestQueueStepCommandsValidationGate:
    """Ensure queue_step_commands validates part_uids before emitting 3D commands."""

    @pytest.fixture()
    def validator(self, tmp_path: Path) -> "PartValidation":
        from backend.agents.tools.part_validation import PartValidation

        profile_dir = tmp_path / "test_vehicle"
        profile_dir.mkdir()
        dtc_map = {
            "dtcs": {
                "P0301": {
                    "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1", "PWR.ENG.COVER.MAIN.TOP"],
                    "primary_part_uid": "PWR.ENG.IGN.SPARKPLUG.CYL1",
                }
            }
        }
        (profile_dir / "dtc_mesh_map.json").write_text(json.dumps(dtc_map))
        (profile_dir / "part_motion_catalog.json").write_text(
            json.dumps({"motions": {}})
        )
        return PartValidation(assets_root=tmp_path)

    def _agent(self, validator: Any | None) -> TroubleshootAgent:
        tools: dict[str, Any] = {}
        if validator is not None:
            tools["part_validation"] = validator
        return TroubleshootAgent(tools=tools)

    def _step(self, part_uids: list[str], action: str = "highlight") -> dict[str, Any]:
        return {
            "index": 1,
            "instruction": "Test step",
            "part_uids": part_uids,
            "3d_action": action,
            "motion": [],
        }

    def test_unknown_uid_is_stripped(self, validator: Any) -> None:
        """Mixed valid/invalid list: only valid UID reaches the bridge commands."""
        agent = self._agent(validator)
        state = empty_state("sess-gate")
        state["vehicle_profile_id"] = "test_vehicle"

        agent.queue_step_commands(
            state,
            self._step(["PWR.ENG.IGN.SPARKPLUG.CYL1", "FAKE.DOES.NOT.EXIST"]),
        )

        cmds = state["pending_commands"]
        assert len(cmds) == 2  # highlight_parts + focus_part
        highlight = next(c for c in cmds if c["method"] == "highlight_parts")
        focus = next(c for c in cmds if c["method"] == "focus_part")
        assert highlight["params"]["part_uids"] == ["PWR.ENG.IGN.SPARKPLUG.CYL1"]
        assert "FAKE.DOES.NOT.EXIST" not in highlight["params"]["part_uids"]
        assert focus["params"]["part_uid"] == "PWR.ENG.IGN.SPARKPLUG.CYL1"

    def test_all_invalid_uids_emits_nothing(self, validator: Any) -> None:
        """When every UID is unknown, no commands are queued at all."""
        agent = self._agent(validator)
        state = empty_state("sess-gate")
        state["vehicle_profile_id"] = "test_vehicle"

        agent.queue_step_commands(state, self._step(["FAKE.A", "FAKE.B"]))

        assert state["pending_commands"] == []

    def test_no_validator_passes_all_uids_through(self) -> None:
        """Without a part_validation tool, UIDs are not filtered (graceful degradation)."""
        agent = self._agent(validator=None)
        state = empty_state("sess-gate")
        state["vehicle_profile_id"] = "test_vehicle"

        agent.queue_step_commands(state, self._step(["ANY.UID.WHATEVER"]))

        cmds = state["pending_commands"]
        assert len(cmds) == 2
        highlight = next(c for c in cmds if c["method"] == "highlight_parts")
        assert "ANY.UID.WHATEVER" in highlight["params"]["part_uids"]

    def test_no_vehicle_profile_id_passes_all_uids_through(self, validator: Any) -> None:
        """Without vehicle_profile_id in state, skip validation and pass UIDs through."""
        agent = self._agent(validator)
        state = empty_state("sess-gate")
        # deliberately do NOT set vehicle_profile_id

        agent.queue_step_commands(state, self._step(["FAKE.UNVALIDATED.UID"]))

        cmds = state["pending_commands"]
        assert len(cmds) == 2
        highlight = next(c for c in cmds if c["method"] == "highlight_parts")
        assert "FAKE.UNVALIDATED.UID" in highlight["params"]["part_uids"]
