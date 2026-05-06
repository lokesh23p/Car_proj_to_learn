"""E2E: P0301 → TroubleshootAgent → every part_uid in output exists in real vehicle assets."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from backend.adapters.llm_router import LLMResponse
from backend.agents.tools.part_validation import PartValidation, _default_assets_root
from backend.agents.tools.rag_retriever import RagRetriever, _default_fixtures_path
from backend.agents.tools.repair_planner import RepairPlanner
from backend.agents.troubleshoot_agent import TroubleshootAgent
from backend.core.state import empty_state

VEHICLE_ID = "generic_dev_vehicle"
_ASSETS_ROOT = _default_assets_root()


def _load_known_uids() -> set[str]:
    """Union of all part UIDs from dtc_mesh_map + part_motion_catalog."""
    known: set[str] = set()
    dtc_path = _ASSETS_ROOT / VEHICLE_ID / "dtc_mesh_map.json"
    for entry in (json.loads(dtc_path.read_text("utf-8")).get("dtcs") or {}).values():
        for uid in entry.get("part_uids") or []:
            known.add(uid)
        if entry.get("primary_part_uid"):
            known.add(entry["primary_part_uid"])
    motion_path = _ASSETS_ROOT / VEHICLE_ID / "part_motion_catalog.json"
    for uid in (json.loads(motion_path.read_text("utf-8")).get("motions") or {}).keys():
        known.add(uid)
    return known


def _llm_with_known_steps() -> Any:
    """Mock LLM returning UIDs that exist in real assets (used if planner falls back to LLM)."""
    llm = AsyncMock()
    llm.complete = AsyncMock(
        return_value=LLMResponse(
            text=json.dumps({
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
                        "instruction": "Replace the spark plug.",
                        "tools": ["spark plug socket (16mm)"],
                        "torque_nm": 25,
                        "warning": "Engine must be cold.",
                        "estimated_minutes": 5,
                        "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
                        "3d_action": "explode",
                    },
                ]
            }),
            model="test",
            provider="test",
        )
    )
    return llm


def _p0301_state() -> Any:
    s = empty_state("sess-e2e-uid")
    s["make"] = "Toyota"
    s["model"] = "Corolla"
    s["year"] = 2020
    s["vehicle_profile_id"] = VEHICLE_ID
    s["dtc_codes"] = ["P0301"]
    s["diagnoses"] = [
        {
            "id": "diag-p0301",
            "cause": "Cylinder 1 misfire — spark plug failure",
            "confidence": 0.91,
            "severity": "warning",
            "recommended_action": "Replace cylinder 1 spark plug",
            "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
            "evidence": ["P0301"],
            "alternatives": [],
        }
    ]
    return s


KNOWN_UIDS: set[str] = _load_known_uids()


@pytest.fixture
def agent() -> TroubleshootAgent:
    return TroubleshootAgent(
        llm=_llm_with_known_steps(),
        tools={
            "repair_planner": RepairPlanner(assets_root=_ASSETS_ROOT),
            "rag_retriever": RagRetriever(fixtures_path=_default_fixtures_path()),
            "part_validation": PartValidation(assets_root=_ASSETS_ROOT),
        },
    )


@pytest.mark.asyncio
class TestUidTo3DPath:
    async def test_repair_step_uids_exist_in_assets(self, agent: TroubleshootAgent) -> None:
        result = await agent.execute(_p0301_state())
        steps = result["repair_steps"]
        assert steps, "Expected at least one repair step for P0301"
        for step in steps:
            for uid in step.get("part_uids") or []:
                assert uid in KNOWN_UIDS, (
                    f"step {step.get('index')}: '{uid}' not in dtc_mesh_map or "
                    f"part_motion_catalog for {VEHICLE_ID}"
                )

    async def test_highlight_command_uids_exist_in_assets(self, agent: TroubleshootAgent) -> None:
        result = await agent.execute(_p0301_state())
        cmds = result.get("pending_commands") or []
        highlight_cmds = [c for c in cmds if c["method"] == "highlight_parts"]
        assert highlight_cmds, "Expected at least one highlight_parts command"
        for cmd in highlight_cmds:
            for uid in cmd["params"].get("part_uids") or []:
                assert uid in KNOWN_UIDS, f"highlight_parts: unknown uid '{uid}'"

    async def test_focus_and_explode_uids_exist_in_assets(self, agent: TroubleshootAgent) -> None:
        result = await agent.execute(_p0301_state())
        for cmd in result.get("pending_commands") or []:
            if cmd["method"] == "focus_part":
                uid = cmd["params"].get("part_uid")
                assert uid in KNOWN_UIDS, f"focus_part: unknown uid '{uid}'"
            elif cmd["method"] == "explode_to_part":
                uid = cmd["params"].get("target_part_uid")
                assert uid in KNOWN_UIDS, f"explode_to_part: unknown uid '{uid}'"

    async def test_validation_gate_strips_all_unknown_uids(self, agent: TroubleshootAgent) -> None:
        """No unknown UID may survive the validation gate into any 3D command."""
        result = await agent.execute(_p0301_state())
        unknown: list[str] = []
        for cmd in result.get("pending_commands") or []:
            params = cmd.get("params") or {}
            for uid in params.get("part_uids") or []:
                if uid not in KNOWN_UIDS:
                    unknown.append(uid)
            for key in ("part_uid", "target_part_uid"):
                uid = params.get(key)
                if uid and uid not in KNOWN_UIDS:
                    unknown.append(uid)
        assert unknown == [], f"Unknown UIDs reached 3D commands: {unknown}"
