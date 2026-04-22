"""Integration test: backend startup injects bridge VIN/DTC/PID readers.

This locks in simulator-first dev behavior: injecting a simulator fault and
triggering scan_request should yield deterministic DTCs/PIDs without requiring
the LangGraph engine to be installed.
"""

from __future__ import annotations

import pytest

from backend.core.bridge import handle_scan_request, inject_simulator_fault, reset_simulator_fault
from backend.core.event_bus import EventBus
from backend.main import app, lifespan


@pytest.mark.asyncio
async def test_scan_request_returns_dtcs_when_simulator_fault_injected() -> None:
    reset_simulator_fault()
    inject_simulator_fault("misfire")

    # Running the FastAPI lifespan triggers reader injection in startup.
    async with lifespan(app):
        bus = EventBus()
        result = await handle_scan_request(
            {"session_id": "sess-inject-1", "scan_type": "quick"}, bus
        )

    assert result["status"] == "ok"
    assert "dtcs" in result
    assert isinstance(result["dtcs"], list)
    assert result["dtcs"], "expected at least one DTC from simulator reader"
    codes = {d.get("code") for d in result["dtcs"]}
    assert "P0301" in codes or "P0303" in codes

