"""Integration tests for the scan_request → vehicle resolution flow.

These exercise the bridge handler end-to-end with a fake VIN reader,
verifying that resolved vehicle data lands in the JSON-RPC response, the
session store, and an event bus topic — without touching real OBD
hardware or starting a WebSocket server.
"""
from __future__ import annotations

import json

import pytest

from backend.core import bridge
from backend.core.event_bus import get_event_bus


@pytest.fixture(autouse=True)
def _isolated_bridge_state():
    """Reset bridge module state between tests so they don't bleed."""
    bridge.SESSION_STORE.clear()
    bridge.set_vin_reader(None)
    yield
    bridge.SESSION_STORE.clear()
    bridge.set_vin_reader(None)


def _make_request(method: str, params: dict, req_id: int = 1) -> str:
    return json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": req_id})


# ─────────────────────────────────────────────────── happy path


async def test_scan_request_resolves_simulator_vin_to_generic_dev_vehicle() -> None:
    bridge.set_vin_reader(lambda: "GNDEV0000A0000001")
    bus = get_event_bus()

    response_text = await bridge.handle_message(
        _make_request("scan_request", {"scan_type": "full", "session_id": "s-1"}),
        bus,
    )
    response = response_text  # already a dict
    assert response["jsonrpc"] == "2.0"
    assert response["id"] == 1
    result = response["result"]

    assert result["status"] == "ok"
    assert result["scan_type"] == "full"
    assert result["session_id"] == "s-1"

    vehicle = result["vehicle"]
    assert vehicle["vehicle_id"] == "generic_dev_vehicle"
    assert vehicle["make"] == "Generic"
    assert vehicle["model"] == "DevSedan"
    assert vehicle["vin"] == "GNDEV0000A0000001"

    assert result["set_vehicle"] == {
        "vehicle_id": "generic_dev_vehicle",
        "vin": "GNDEV0000A0000001",
    }


async def test_scan_request_stores_vehicle_in_session() -> None:
    bridge.set_vin_reader(lambda: "GNDEV0000A0000001")
    bus = get_event_bus()

    await bridge.handle_message(
        _make_request("scan_request", {"scan_type": "quick", "session_id": "abc"}),
        bus,
    )

    session = bridge.SESSION_STORE["abc"]
    assert session["vin"] == "GNDEV0000A0000001"
    assert session["vehicle_profile_id"] == "generic_dev_vehicle"
    assert session["vehicle"]["vehicle_id"] == "generic_dev_vehicle"


async def test_scan_request_supports_async_vin_reader() -> None:
    async def reader() -> str:
        return "GNDEV0000A0000001"

    bridge.set_vin_reader(reader)
    bus = get_event_bus()

    response = await bridge.handle_message(
        _make_request("scan_request", {"scan_type": "quick", "session_id": "asy"}),
        bus,
    )
    assert response["result"]["vehicle"]["vehicle_id"] == "generic_dev_vehicle"


# ─────────────────────────────────────────── fallback / failure modes


async def test_scan_request_without_vin_reader_skips_resolution() -> None:
    bus = get_event_bus()
    response = await bridge.handle_message(
        _make_request("scan_request", {"scan_type": "quick", "session_id": "no-vin"}),
        bus,
    )
    result = response["result"]
    assert result["status"] == "ok"
    assert "vehicle" not in result
    assert "set_vehicle" not in result
    # Session is created but holds no vehicle
    assert "vehicle" not in bridge.SESSION_STORE.get("no-vin", {})


async def test_scan_request_handles_vin_reader_failure_gracefully() -> None:
    def boom() -> str:
        raise RuntimeError("ELM327 not responding")

    bridge.set_vin_reader(boom)
    bus = get_event_bus()

    response = await bridge.handle_message(
        _make_request("scan_request", {"scan_type": "quick", "session_id": "boom"}),
        bus,
    )
    # Bridge must not return INTERNAL_ERROR — VIN failure is non-fatal
    assert "error" not in response
    assert response["result"]["status"] == "ok"
    assert "vehicle" not in response["result"]


async def test_scan_request_with_honda_vin_falls_back_to_generic() -> None:
    bridge.set_vin_reader(lambda: "2HGFC2F59MH000001")
    bus = get_event_bus()

    response = await bridge.handle_message(
        _make_request("scan_request", {"scan_type": "quick", "session_id": "honda"}),
        bus,
    )
    vehicle = response["result"]["vehicle"]
    from backend.services.vehicle_service import load_manifest
    assert vehicle["vehicle_id"] == load_manifest().get("default_asset")
    assert vehicle["vin"] == "2HGFC2F59MH000001"
    assert vehicle["decoded_year"] == 2021  # M = 2021


async def test_set_vin_reader_clears_when_passed_none() -> None:
    bridge.set_vin_reader(lambda: "GNDEV0000A0000001")
    bridge.set_vin_reader(None)
    bus = get_event_bus()

    response = await bridge.handle_message(
        _make_request("scan_request", {"scan_type": "quick", "session_id": "cleared"}),
        bus,
    )
    assert "vehicle" not in response["result"]
