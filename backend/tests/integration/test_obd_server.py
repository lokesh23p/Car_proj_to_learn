"""Integration tests for the OBD-II FastMCP server, end-to-end via simulator.

These tests do NOT spawn a subprocess — instead they call ``mcp.call_tool``
in-process against a server initialized with ``--simulator``. That
exercises the full FastMCP registration, dispatch, and serialization
path while staying fast and deterministic.

The simulator emits canned responses for a 2020 Toyota Corolla with
three stored DTCs (P0101, P0230, P0520), one pending DTC (P0230), VIN
``JTDKN3DU5A0000001``, and a small set of live PIDs.
"""
from __future__ import annotations

import json
from typing import Any

import pytest

from backend.mcp_servers import obd_server
from backend.services.connector.elm327_simulator import SIM_VIN


@pytest.fixture
def server():
    """Initialize the module-level client with the simulator and clear audit."""
    obd_server.init_client(simulator=True)
    obd_server.AUDIT_TRAIL.clear()
    yield obd_server
    obd_server.shutdown_client()


async def _call(name: str, args: dict[str, Any] | None = None) -> Any:
    """Invoke a FastMCP tool and unwrap the result into native Python.

    FastMCP returns a 2-tuple ``(content_blocks, structured)`` for tools
    whose return type is a primitive or list, and a bare list of
    ``TextContent`` blocks for dict-returning tools. This helper smooths
    over both shapes so tests can assert against plain dicts and lists.
    """
    result = await obd_server.mcp.call_tool(name, args or {})
    if isinstance(result, tuple):
        structured = result[1]
        if isinstance(structured, dict) and "result" in structured:
            return structured["result"]
        return structured
    if result and hasattr(result[0], "text"):
        return json.loads(result[0].text)
    return result


# ─────────────────────────────────────────────────────────── registration


async def test_all_expected_tools_are_registered(server) -> None:
    tools = await obd_server.mcp.list_tools()
    names = {t.name for t in tools}
    assert {
        "read_vin",
        "read_dtcs",
        "read_pid",
        "read_freeze_frame",
        "get_protocol_info",
    } <= names


# ──────────────────────────────────────────────────────────────── tools


async def test_read_vin_returns_seventeen_chars(server) -> None:
    vin = await _call("read_vin")
    assert vin == SIM_VIN
    assert isinstance(vin, str)
    assert len(vin) == 17


async def test_read_dtcs_merges_stored_and_pending(server) -> None:
    dtcs = await _call("read_dtcs")
    assert isinstance(dtcs, list)
    assert all(set(d.keys()) == {"code", "status"} for d in dtcs)
    codes = {d["code"]: d["status"] for d in dtcs}
    # All three stored codes present, marked stored
    assert codes["P0101"] == "stored"
    assert codes["P0230"] == "stored"
    assert codes["P0520"] == "stored"
    # P0230 is also in pending — must be deduped to a single "stored" entry
    assert sum(1 for d in dtcs if d["code"] == "P0230") == 1


async def test_read_pid_returns_labelled_dict(server) -> None:
    rpm = await _call("read_pid", {"pid": "0C"})
    assert set(rpm.keys()) == {"pid", "value", "unit", "timestamp"}
    assert rpm["pid"] == "0C"
    assert rpm["value"] == pytest.approx(750.0)
    assert rpm["unit"] == "rpm"
    # timestamp is ISO-8601 — should at least parse with `T` separator
    assert "T" in rpm["timestamp"]


async def test_read_pid_normalizes_lowercase_input(server) -> None:
    coolant = await _call("read_pid", {"pid": "05"})
    assert coolant["value"] == pytest.approx(92.0)
    assert coolant["unit"] == "°C"


async def test_read_pid_unknown_returns_null_value(server) -> None:
    out = await _call("read_pid", {"pid": "99"})
    assert out["pid"] == "99"
    assert out["value"] is None
    assert out["unit"] == ""


async def test_read_freeze_frame_returns_snapshot(server) -> None:
    frame = await _call("read_freeze_frame", {"dtc_code": "P0101"})
    assert frame["dtc_code"] == "P0101"
    assert frame["frame"] == 0
    assert frame["freeze_dtc"] == "P0101"
    assert frame["rpm"] == pytest.approx(750.0)
    assert frame["coolant_temp"] == pytest.approx(92.0)
    assert frame["intake_air_temp"] == pytest.approx(35.0)
    assert frame["throttle"] == pytest.approx(15.3, abs=0.05)


async def test_get_protocol_info_returns_voltage_and_protocol(server) -> None:
    info = await _call("get_protocol_info")
    assert set(info.keys()) == {"voltage", "protocol"}
    assert info["voltage"] == pytest.approx(12.4)
    assert "ISO 15765-4" in info["protocol"]


# ────────────────────────────────────────────────────────────── audit


async def test_audit_trail_records_every_command(server) -> None:
    # init_client already populated the trail with the ATZ→ATSP0 handshake
    obd_server.AUDIT_TRAIL.clear()
    await _call("read_vin")
    cmds = [e["cmd"] for e in obd_server.AUDIT_TRAIL]
    assert "0902" in cmds
    assert all(e["ok"] is True for e in obd_server.AUDIT_TRAIL)
    assert all("ts" in e and "reply" in e for e in obd_server.AUDIT_TRAIL)


async def test_audit_trail_captures_handshake(server) -> None:
    # Re-init so we capture the handshake fresh into a clean trail
    obd_server.shutdown_client()
    obd_server.AUDIT_TRAIL.clear()
    obd_server.init_client(simulator=True)
    cmds = [e["cmd"] for e in obd_server.AUDIT_TRAIL]
    for required in ("ATZ", "ATE0", "ATL0", "ATS0", "ATH1", "ATSP0"):
        assert required in cmds


async def test_audit_trail_records_freeze_frame_subcommands(server) -> None:
    obd_server.AUDIT_TRAIL.clear()
    await _call("read_freeze_frame", {"dtc_code": "P0101"})
    cmds = [e["cmd"] for e in obd_server.AUDIT_TRAIL]
    # Mode 02 PID 02 (freeze DTC) and at least the four sensor PIDs
    assert "020200" in cmds
    assert "020C00" in cmds
    assert "020500" in cmds
    assert "020F00" in cmds
    assert "021100" in cmds
