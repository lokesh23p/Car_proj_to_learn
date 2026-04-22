"""Unit tests for backend.agents.troubleshoot_agent and repair_planner."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from backend.adapters.llm_router import LLMResponse
from backend.agents.tools.rag_retriever import RagRetriever, _default_fixtures_path
from backend.agents.tools.repair_planner import (
    RepairPlanner,
    _default_assets_root,
)
from backend.agents.troubleshoot_agent import (
    TROUBLESHOOT_PROMPT,
    TroubleshootAgent,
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
    s["vehicle_profile_id"] = "toyota_corolla_2020"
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
            "PWR.ENG.IGN.CYLHEAD.COIL.CYL1", "toyota_corolla_2020"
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
            "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1", "toyota_corolla_2020"
        )
        assert result["ok"] is True
        assert result["sequence_key"] == "spark_plug_cyl1"
        assert result["match_type"] in ("trailing_segment", "exact")
        assert len(result["steps"]) == 4
        # Step 1 touches the engine cover
        assert "PWR.ENG.COVER.MAIN.TOP" in result["steps"][0]["part_uids"]

    def test_no_sequence_for_unknown_part(self, planner: RepairPlanner) -> None:
        result = planner.plan("PWR.ENG.ZZZ.UNKNOWN", "toyota_corolla_2020")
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
                "vehicle_profile_id": "toyota_corolla_2020",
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
        assert len(explode_cmds) == 1
        assert explode_cmds[0]["params"]["up_to_step"] == 1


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
        state["vehicle_profile_id"] = "toyota_corolla_2020"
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
        ):
            assert field in TROUBLESHOOT_PROMPT
