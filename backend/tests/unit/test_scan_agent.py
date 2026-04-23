"""Unit tests for backend.agents.scan_agent."""
from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from backend.agents.scan_agent import ScanAgent
from backend.core.state import empty_state


class TestScanAgent:
    @pytest.mark.asyncio
    async def test_reuses_existing_telemetry_and_routes_to_diagnostic(self) -> None:
        scanner = AsyncMock()
        scanner.run = AsyncMock()
        agent = ScanAgent(tools={"obd_scanner": scanner})

        state = empty_state("sess-scan-reuse")
        state["dtc_codes"] = [{"code": "P0301", "description": "misfire", "severity": "warning"}]

        result = await agent.execute(state)

        scanner.run.assert_not_awaited()
        assert result["next_agent"] == "diagnostic"
        assert result["audit_log"][-1]["outputs"]["scan_status"] == "reused"

    @pytest.mark.asyncio
    async def test_scans_when_state_empty_and_hydrates_fields(self) -> None:
        scanner = AsyncMock()
        scanner.run = AsyncMock(
            return_value={
                "ok": True,
                "vin": "GNDEV0000A0000001",
                "dtcs": [{"code": "P0301", "description": "misfire", "severity": "warning"}],
                "pids": [{"pid": "0C", "name": "rpm", "value": 850.0, "unit": "rpm"}],
            }
        )
        agent = ScanAgent(tools={"obd_scanner": scanner})
        state = empty_state("sess-scan-read")

        result = await agent.execute(state)

        scanner.run.assert_awaited_once()
        assert result["vin"] == "GNDEV0000A0000001"
        assert result["dtc_codes"][0]["code"] == "P0301"
        assert result["sensor_readings"][0]["pid"] == "0C"
        assert result["next_agent"] == "diagnostic"
        assert result["vehicle_profile_id"] == "generic_dev_vehicle"

    @pytest.mark.asyncio
    async def test_no_data_routes_to_end_and_emits_message(self) -> None:
        scanner = AsyncMock()
        scanner.run = AsyncMock(return_value={"ok": True, "vin": "", "dtcs": [], "pids": []})
        agent = ScanAgent(tools={"obd_scanner": scanner})
        state = empty_state("sess-scan-empty")

        result = await agent.execute(state)

        assert result["next_agent"] == "END"
        assert (result.get("messages") or [])[-1]["role"] == "assistant"
        assert "Scan complete" in (result.get("messages") or [])[-1]["content"]

    @pytest.mark.asyncio
    async def test_scanner_error_fails_soft_to_end(self) -> None:
        scanner = AsyncMock()
        scanner.run = AsyncMock(side_effect=RuntimeError("read failed"))
        agent = ScanAgent(tools={"obd_scanner": scanner})
        state = empty_state("sess-scan-error")

        result = await agent.execute(state)

        assert result["next_agent"] == "END"
        assert "scan_error" in result["audit_log"][-1]["outputs"]["scan_status"]
