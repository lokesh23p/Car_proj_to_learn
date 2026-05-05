"""Unit tests for runtime troubleshoot toolchain."""
from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock

import pytest

from backend.adapters.llm_router import LLMResponse
from backend.agents.tools.dtc_resolver import DtcResolver
from backend.agents.tools.part_context_lookup import PartContextLookup
from backend.agents.tools.part_motion_lookup import PartMotionLookup
from backend.agents.tools.part_validation import PartValidation
from backend.agents.troubleshoot_agent import TroubleshootAgent
from backend.core.state import empty_state


def _llm_returning_json(payload: dict[str, Any]) -> Any:
    llm = AsyncMock()
    llm.complete = AsyncMock(
        return_value=LLMResponse(
            text=json.dumps(payload), model="qwen-plus", provider="qwen_cloud"
        )
    )
    return llm


def _runtime_tools() -> dict[str, Any]:
    dtc = DtcResolver()
    validation = PartValidation()
    motion = PartMotionLookup()
    context = PartContextLookup(
        tools={
            "dtc_resolver": dtc,
            "part_validation": validation,
            "part_motion_lookup": motion,
        }
    )
    return {
        "dtc_resolver": dtc,
        "part_validation": validation,
        "part_motion_lookup": motion,
        "part_context_lookup": context,
    }


def _state() -> Any:
    s = empty_state("sess-runtime")
    s["vehicle_profile_id"] = "generic_dev_vehicle"
    s["dtc_codes"] = [{"code": "P0301", "description": "Misfire"}]
    s["diagnoses"] = [
        {
            "id": "diag-1",
            "cause": "Cylinder 1 misfire",
            "confidence": 0.9,
            "severity": "warning",
            "recommended_action": "Inspect and replace spark plug if needed",
            "affected_part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
            "root_cause_part_uid": "PWR.ENG.IGN.SPARKPLUG.CYL1",
            "evidence": [],
            "alternatives": [],
        }
    ]
    return s


class TestPartMotionLookup:
    def test_lookup_expands_prerequisites_before_target(self) -> None:
        tool = PartMotionLookup()
        out = tool.lookup("generic_dev_vehicle", ["PWR.ENG.VLV.ROCKERAXLE.1"])

        assert out["ok"] is True
        uids = [m["part_uid"] for m in out["motions"]]
        assert "BDY.EXT.PNL.BONNET" in uids
        assert "PWR.ENG.CYLHD.COVER" in uids
        assert "PWR.ENG.VLV.CAMPULLEY.1" in uids
        assert uids.index("BDY.EXT.PNL.BONNET") < uids.index("PWR.ENG.CYLHD.COVER")
        assert uids.index("PWR.ENG.CYLHD.COVER") < uids.index("PWR.ENG.VLV.CAMPULLEY.1")
        assert uids.index("PWR.ENG.VLV.CAMPULLEY.1") < uids.index("PWR.ENG.VLV.ROCKERAXLE.1")
        assert uids[-1] == "PWR.ENG.VLV.ROCKERAXLE.1"

    def test_lookup_known_part(self) -> None:
        tool = PartMotionLookup()
        out = tool.lookup("generic_dev_vehicle", ["PWR.ENG.IGN.SPARKPLUG.CYL1"])
        assert out["ok"] is True
        assert out["motions"][-1]["part_uid"] == "PWR.ENG.IGN.SPARKPLUG.CYL1"

    def test_lookup_unknown_part(self) -> None:
        tool = PartMotionLookup()
        out = tool.lookup("generic_dev_vehicle", ["NO.SUCH.PART"])
        assert out["ok"] is False
        assert "NO.SUCH.PART" in out["missing_part_uids"]

    def test_lookup_dedupes_shared_prerequisites_and_preserves_zero_distance(self) -> None:
        tool = PartMotionLookup(
            preloaded={
                "test_vehicle": {
                    "motions": {
                        "A": {
                            "removal_axis": [1, 0, 0],
                            "explosion_distance": 0,
                            "prerequisites": [],
                        },
                        "B": {
                            "removal_axis": [0, 1, 0],
                            "explosion_distance": 0.2,
                            "prerequisites": ["A"],
                        },
                        "C": {
                            "removal_axis": [0, 0, 1],
                            "explosion_distance": 0.3,
                            "prerequisites": ["A"],
                        },
                    }
                }
            }
        )

        out = tool.lookup("test_vehicle", ["B", "C"])

        assert out["ok"] is True
        assert [m["part_uid"] for m in out["motions"]] == ["A", "B", "C"]
        assert out["motions"][0]["explosion_distance"] == 0

    def test_lookup_reports_missing_prerequisite(self) -> None:
        tool = PartMotionLookup(
            preloaded={
                "test_vehicle": {
                    "motions": {
                        "A": {
                            "removal_axis": [1, 0, 0],
                            "explosion_distance": 0.1,
                            "prerequisites": ["MISSING"],
                        }
                    }
                }
            }
        )

        out = tool.lookup("test_vehicle", ["A"])

        assert out["ok"] is False
        assert "MISSING" in out["missing_part_uids"]
        assert "missing prerequisite" in out["error"]

    def test_lookup_reports_prerequisite_cycle(self) -> None:
        tool = PartMotionLookup(
            preloaded={
                "test_vehicle": {
                    "motions": {
                        "A": {
                            "removal_axis": [1, 0, 0],
                            "explosion_distance": 0.1,
                            "prerequisites": ["B"],
                        },
                        "B": {
                            "removal_axis": [0, 1, 0],
                            "explosion_distance": 0.2,
                            "prerequisites": ["A"],
                        },
                    }
                }
            }
        )

        out = tool.lookup("test_vehicle", ["A"])

        assert out["ok"] is False
        assert "cycle" in out["error"]


class TestRuntimeTroubleshoot:
    @pytest.mark.asyncio
    async def test_runtime_path_enriches_motion(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AUTODIAG_RUNTIME_TROUBLESHOOT", "1")
        agent = TroubleshootAgent(
            llm=_llm_returning_json(
                {
                    "steps": [
                        {
                            "instruction": "Remove cylinder 1 spark plug.",
                            "tools": ["10mm socket"],
                            "torque_nm": 10,
                            "warning": None,
                            "estimated_minutes": 4,
                            "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
                            "3d_action": "explode",
                        }
                    ]
                }
            ),
            tools=_runtime_tools(),
        )
        result = await agent.execute(_state())
        steps = result["repair_steps"]
        assert len(steps) == 1
        assert steps[0]["motion"]
        assert steps[0]["motion"][-1]["part_uid"] == "PWR.ENG.IGN.SPARKPLUG.CYL1"
        explode = [c for c in result.get("pending_commands") or [] if c["method"] == "explode_to_part"]
        assert explode
        assert explode[0]["params"]["motion"]

    def test_runtime_enrichment_expands_motion_chain(self) -> None:
        motion = PartMotionLookup(
            preloaded={
                "test_vehicle": {
                    "motions": {
                        "A": {
                            "removal_axis": [1, 0, 0],
                            "explosion_distance": 0.1,
                            "prerequisites": [],
                        },
                        "B": {
                            "removal_axis": [0, 1, 0],
                            "explosion_distance": 0.2,
                            "prerequisites": ["A"],
                        },
                    }
                }
            }
        )
        agent = TroubleshootAgent(llm=None, tools={"part_motion_lookup": motion})

        steps, issues = agent._validate_and_enrich_runtime_steps(  # noqa: SLF001
            [
                {
                    "instruction": "Remove B.",
                    "part_uids": ["B"],
                    "3d_action": "explode",
                }
            ],
            "test_vehicle",
        )

        assert issues == []
        assert steps[0]["3d_action"] == "explode"
        assert [m["part_uid"] for m in steps[0]["motion"]] == ["A", "B"]

    def test_runtime_enrichment_skips_motions_already_removed(self) -> None:
        motion = PartMotionLookup(
            preloaded={
                "test_vehicle": {
                    "motions": {
                        "A": {
                            "removal_axis": [1, 0, 0],
                            "explosion_distance": 0.1,
                            "prerequisites": [],
                        },
                        "B": {
                            "removal_axis": [0, 1, 0],
                            "explosion_distance": 0.2,
                            "prerequisites": ["A"],
                        },
                        "C": {
                            "removal_axis": [0, 0, 1],
                            "explosion_distance": 0.3,
                            "prerequisites": ["A", "B"],
                        },
                    }
                }
            }
        )
        agent = TroubleshootAgent(llm=None, tools={"part_motion_lookup": motion})

        steps, issues = agent._validate_and_enrich_runtime_steps(  # noqa: SLF001
            [
                {"instruction": "Remove A.", "part_uids": ["A"], "3d_action": "explode"},
                {"instruction": "Remove C.", "part_uids": ["C"], "3d_action": "explode"},
            ],
            "test_vehicle",
        )

        assert issues == []
        assert [m["part_uid"] for m in steps[0]["motion"]] == ["A"]
        assert [m["part_uid"] for m in steps[1]["motion"]] == ["B", "C"]

    def test_runtime_enrichment_downgrades_when_chain_metadata_missing(self) -> None:
        motion = PartMotionLookup(
            preloaded={
                "test_vehicle": {
                    "motions": {
                        "A": {
                            "removal_axis": [1, 0, 0],
                            "explosion_distance": 0.1,
                            "prerequisites": ["MISSING"],
                        }
                    }
                }
            }
        )
        agent = TroubleshootAgent(llm=None, tools={"part_motion_lookup": motion})

        steps, issues = agent._validate_and_enrich_runtime_steps(  # noqa: SLF001
            [
                {
                    "instruction": "Remove A.",
                    "part_uids": ["A"],
                    "3d_action": "explode",
                }
            ],
            "test_vehicle",
        )

        assert steps[0]["3d_action"] == "focus"
        assert steps[0]["motion"] == []
        assert "Motion metadata unavailable" in (steps[0].get("warning") or "")
        assert any("missing motion metadata" in issue for issue in issues)

    def test_validator_downgrades_explode_when_motion_missing(self) -> None:
        agent = TroubleshootAgent(llm=None, tools={"part_validation": PartValidation()})
        steps, issues = agent._validate_and_enrich_runtime_steps(  # noqa: SLF001
            [
                {
                    "instruction": "Remove spark plug.",
                    "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
                    "3d_action": "explode",
                    "motion": [],
                }
            ],
            "generic_dev_vehicle",
        )
        assert len(steps) == 1
        assert steps[0]["3d_action"] == "focus"
        assert "Motion metadata unavailable" in (steps[0].get("warning") or "")
