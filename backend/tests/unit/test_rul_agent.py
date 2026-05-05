"""Unit tests for backend.agents.rul_agent."""
from __future__ import annotations

import pytest

from backend.agents.rul_agent import RulAgent
from backend.core.state import empty_state


def _reading(pid: str, value: float, timestamp: float) -> dict:
    return {"pid": pid, "name": pid, "value": value, "timestamp": timestamp, "unit": ""}


@pytest.mark.asyncio
async def test_rul_agent_updates_state_audit_and_overlay_command() -> None:
    state = empty_state("rul-agent")
    state["sensor_history"] = [
        _reading("BATTERY", 14.0, float(i)) for i in range(20)
    ]

    result = await RulAgent().execute(state)

    assert result["next_agent"] == "END"
    assert result["rul_estimates"]
    assert result["rul_last_updated"] is not None
    assert result["audit_log"][-1]["agent"] == "rul"
    assert result["audit_log"][-1]["action"] == "estimate_rul"

    command = result["pending_commands"][-1]
    assert command["method"] == "show_rul_overlay"
    assert all(e["confidence"] >= 0.60 for e in command["params"]["estimates"])
    assert len(command["params"]["estimates"]) < len(result["rul_estimates"])
