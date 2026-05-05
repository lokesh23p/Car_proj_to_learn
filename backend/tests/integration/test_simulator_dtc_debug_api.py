"""Integration tests for simulator DTC debug endpoints exposed by backend.main."""
from __future__ import annotations

import pytest

from backend.main import (
    DtcSelectionItem,
    DtcSelectionRequest,
    DtcToggleRequest,
    app,
    debug_dtc_catalog,
    debug_set_dtc_selection,
    debug_toggle_dtc,
    lifespan,
)


@pytest.mark.asyncio
async def test_debug_dtc_catalog_contains_defaults() -> None:
    async with lifespan(app):
        payload = await debug_dtc_catalog()

    assert payload["simulator"] is True
    assert isinstance(payload["catalog"], list)
    assert isinstance(payload["presets"], list)
    assert payload["active_preset_id"] == "default_confidence"
    active = payload["active_dtcs"]
    assert "P0101" in active["stored"]
    assert "P0230" in active["pending"]


@pytest.mark.asyncio
async def test_debug_dtc_selection_and_toggle_update_runtime_state() -> None:
    async with lifespan(app):
        selection_payload = await debug_set_dtc_selection(
            DtcSelectionRequest(
                selection=[
                    DtcSelectionItem(code="P0171", statuses=["stored"]),
                    DtcSelectionItem(code="P0300", statuses=["pending"]),
                ]
            )
        )
        assert selection_payload["status"] == "ok"
        assert selection_payload["active_dtcs"]["stored"] == ["P0171"]
        assert selection_payload["active_dtcs"]["pending"] == ["P0300"]
        assert selection_payload["active_preset_id"] is None

        toggled = await debug_toggle_dtc(
            DtcToggleRequest(code="P0301", status="pending", enabled=True)
        )
        assert toggled["status"] == "ok"
        assert "P0301" in toggled["active_dtcs"]["pending"]


@pytest.mark.asyncio
async def test_debug_dtc_selection_can_apply_preset_payload() -> None:
    async with lifespan(app):
        payload = await debug_set_dtc_selection(
            DtcSelectionRequest(
                selection=[
                    DtcSelectionItem(code="P0300", statuses=["stored"]),
                    DtcSelectionItem(code="P0301", statuses=["pending"]),
                    DtcSelectionItem(code="P0171", statuses=["pending"]),
                ]
            )
        )

    assert payload["status"] == "ok"
    assert payload["active_dtcs"]["stored"] == ["P0300"]
    assert payload["active_dtcs"]["pending"] == ["P0301", "P0171"]
    assert payload["active_preset_id"] == "misfire_lean"
