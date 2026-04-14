"""FastMCP server exposing OBD-II read services from an ELM327 adapter.

Implements the safe (read-only) subset of OBD-II from the ``obd-diag``
skill: Mode 01 PIDs, Mode 02 freeze frame, Mode 03 / 07 DTCs, Mode 09
VIN, plus the ELM327's own ATRV / ATDP status commands. CAN-write
services (Mode 04 ClearDTCs, UDS ``0x2E`` WriteDataByIdentifier, ``0x31``
RoutineControl) are intentionally NOT exposed here — see CLAUDE.md
section 8 and the ``obd-diag`` skill for the full safety table.

Every command sent to the adapter is appended to ``AUDIT_TRAIL`` and
emitted via the ``audit.obd`` logger, satisfying the "every CAN frame
must be logged" rule.

License: only FastMCP (MIT, via ``mcp``) and pyserial (BSD-3, transitive)
are used. No GPL contamination.
"""
from __future__ import annotations

import argparse
import logging
import math
from datetime import datetime, timezone
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

from backend.services.connector.elm327_client import (
    PID_DECODERS,
    ELM327Client,
    ELM327Error,
)
from backend.services.connector.elm327_simulator import ELM327Simulator

log = logging.getLogger(__name__)
audit_log = logging.getLogger("audit.obd")

mcp = FastMCP("autodiag-obd")

PID_UNITS: dict[str, str] = {
    "04": "%",
    "05": "°C",
    "0B": "kPa",
    "0C": "rpm",
    "0D": "km/h",
    "0F": "°C",
    "10": "g/s",
    "11": "%",
    "2F": "%",
    "33": "kPa",
    "42": "V",
    "46": "°C",
}

# Sensor PIDs queried by ``read_freeze_frame``. Each tuple maps the
# Mode 01 PID hex to the result-dict key the tool emits.
FREEZE_FRAME_PIDS: list[tuple[str, str]] = [
    ("0C", "rpm"),
    ("05", "coolant_temp"),
    ("0F", "intake_air_temp"),
    ("11", "throttle"),
]

AUDIT_TRAIL: list[dict[str, Any]] = []

_client: Optional[ELM327Client] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _record_audit(cmd: str, reply: Optional[str], error: Optional[str]) -> None:
    entry: dict[str, Any] = {"ts": _now_iso(), "cmd": cmd, "ok": error is None}
    if reply is not None:
        entry["reply"] = reply
    if error is not None:
        entry["error"] = error
    AUDIT_TRAIL.append(entry)
    if error is None:
        audit_log.info("ELM327 cmd=%s reply=%s", cmd, reply)
    else:
        audit_log.error("ELM327 cmd=%s error=%s", cmd, error)


def _install_audit_wrapper(client: ELM327Client) -> None:
    """Wrap ``client._cmd`` so every request is logged to ``AUDIT_TRAIL``.

    Works for both the real ELM327Client and the simulator subclass — the
    wrap happens after instance construction, so subclass overrides are
    honoured.
    """
    original_cmd = client._cmd

    def wrapped(cmd: str) -> str:
        try:
            reply = original_cmd(cmd)
        except Exception as exc:
            _record_audit(cmd, None, repr(exc))
            raise
        _record_audit(cmd, reply, None)
        return reply

    client._cmd = wrapped  # type: ignore[method-assign]


def init_client(
    port: str = "/dev/ttyUSB0",
    baud: int = 38400,
    simulator: bool = False,
) -> ELM327Client:
    """Initialize the module-level ELM327 client and run its handshake.

    Args:
        port: Serial device path. Ignored when ``simulator`` is True.
        baud: Serial baud rate. Default 38400 (ELM327 stock).
        simulator: When True, use ``ELM327Simulator`` instead of opening a
            real serial port. Required for tests and for offline
            development without hardware.

    Returns:
        The initialized client instance, also stored at module scope so
        the ``@mcp.tool()`` functions can find it.
    """
    global _client
    client: ELM327Client = (
        ELM327Simulator() if simulator else ELM327Client(port=port, baud=baud)
    )
    _install_audit_wrapper(client)
    client._init_adapter()
    _client = client
    log.info(
        "OBD MCP server: client ready (simulator=%s, port=%s)", simulator, port
    )
    return client


def shutdown_client() -> None:
    """Close the active client and clear the module-level reference."""
    global _client
    if _client is not None:
        try:
            _client.disconnect()
        finally:
            _client = None


def _require_client() -> ELM327Client:
    if _client is None:
        raise ELM327Error("OBD client not initialized — call init_client() first")
    return _client


# ───────────────────────────────────────────────────────────────── tools


@mcp.tool()
def read_vin() -> str:
    """Read the 17-character VIN via Mode 09 PID 02.

    Returns the VIN string, or an empty string if the ECU did not respond.
    """
    return _require_client().read_vin()


@mcp.tool()
def read_dtcs() -> list[dict]:
    """Read confirmed and pending DTCs and return them as one merged list.

    Each entry is shaped like ``{"code": "P0301", "status": "stored"}`` or
    ``{"code": "P0420", "status": "pending"}``. A code that appears in
    both Mode 03 and Mode 07 is reported once with ``status="stored"``,
    since "stored" is the more advanced state.
    """
    client = _require_client()
    stored = client.read_dtcs()
    pending = client.read_pending_dtcs()
    out: list[dict] = []
    seen: set[str] = set()
    for code in stored:
        out.append({"code": code, "status": "stored"})
        seen.add(code)
    for code in pending:
        if code in seen:
            continue
        out.append({"code": code, "status": "pending"})
        seen.add(code)
    return out


@mcp.tool()
def read_pid(pid: str) -> dict:
    """Read a single Mode 01 live parameter and return a labelled dict.

    Args:
        pid: Two-character hex PID, e.g. ``"0C"`` for engine RPM. Case
            insensitive; leading zeros are filled.

    Returns:
        ``{"pid", "value", "unit", "timestamp"}``. ``value`` is ``None``
        when the ECU returned ``NO DATA`` or the PID has no decoder.
        ``unit`` is the empty string for unknown PIDs.
    """
    pid_u = pid.upper().zfill(2)
    raw = _require_client().read_pid(pid_u)
    value: Any = None if math.isnan(raw) else float(raw)
    return {
        "pid": pid_u,
        "value": value,
        "unit": PID_UNITS.get(pid_u, ""),
        "timestamp": _now_iso(),
    }


@mcp.tool()
def read_freeze_frame(dtc_code: str) -> dict:
    """Read the freeze-frame snapshot for the most recent DTC via Mode 02.

    OBD-II Mode 02 returns the sensor values captured at the moment a
    DTC was confirmed. ``dtc_code`` is recorded for audit context but the
    underlying request always queries frame ``00`` — the most recent
    DTC's frame, which is the SAE J1979 default.

    Args:
        dtc_code: The DTC the caller believes triggered this frame, e.g.
            ``"P0301"``. Echoed back in the result for traceability.

    Returns:
        ``{"dtc_code", "frame", "freeze_dtc", "rpm", "coolant_temp",
        "intake_air_temp", "throttle"}``. Sensor keys may be ``None`` if
        the ECU did not log them in this frame.
    """
    client = _require_client()
    snapshot: dict[str, Any] = {
        "dtc_code": dtc_code,
        "frame": 0,
        "freeze_dtc": None,
    }

    # PID 02 under Mode 02 = the DTC that triggered the freeze frame
    reply = client._cmd("020200")
    if "NO DATA" not in reply.upper():
        data = ELM327Client._hex_bytes(reply)
        for i in range(len(data) - 4):
            if data[i] == 0x42 and data[i + 1] == 0x02:
                # data[i+2] = frame number, data[i+3:i+5] = DTC bytes
                b1, b2 = data[i + 3], data[i + 4]
                if not (b1 == 0 and b2 == 0):
                    snapshot["freeze_dtc"] = ELM327Client._decode_dtc(b1, b2)
                break

    for pid_hex, key in FREEZE_FRAME_PIDS:
        snapshot[key] = _read_freeze_pid(client, pid_hex)

    return snapshot


def _read_freeze_pid(client: ELM327Client, pid_hex: str) -> Optional[float]:
    """Read one Mode 02 sensor PID and decode it via the Mode 01 formula table."""
    reply = client._cmd(f"02{pid_hex}00")
    if "NO DATA" in reply.upper():
        return None
    data = ELM327Client._hex_bytes(reply)
    pid_int = int(pid_hex, 16)
    payload: list[int] = []
    for i in range(len(data) - 2):
        if data[i] == 0x42 and data[i + 1] == pid_int:
            payload = data[i + 3 :]  # skip frame-number byte
            break
    decoder = PID_DECODERS.get(pid_hex)
    if decoder is None or not payload:
        return None
    try:
        return float(decoder(payload))
    except (IndexError, ValueError):
        return None


@mcp.tool()
def get_protocol_info() -> dict:
    """Read adapter status: battery voltage (ATRV) and active protocol (ATDP).

    Returns:
        ``{"voltage": float|None, "protocol": str}``. ``voltage`` is in
        volts; ``None`` if the adapter response could not be parsed.
        ``protocol`` is the human-readable string ELM327 reports, e.g.
        ``"ISO 15765-4 (CAN 11/500)"``.
    """
    client = _require_client()
    voltage_reply = client._cmd("ATRV")
    protocol_reply = client._cmd("ATDP")

    voltage: Optional[float] = None
    cleaned = voltage_reply.strip().upper().rstrip("V")
    try:
        voltage = float(cleaned)
    except ValueError:
        voltage = None

    return {"voltage": voltage, "protocol": protocol_reply.strip()}


# ─────────────────────────────────────────────────────── CLI entrypoint


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="autodiag-obd-mcp",
        description="AutoDiag OBD-II MCP server (read-only)",
    )
    parser.add_argument(
        "--port",
        default="/dev/ttyUSB0",
        help="Serial device path for the ELM327 adapter (default: /dev/ttyUSB0)",
    )
    parser.add_argument(
        "--baud",
        type=int,
        default=38400,
        help="Serial baud rate (default: 38400)",
    )
    parser.add_argument(
        "--simulator",
        action="store_true",
        help="Use the in-memory ELM327 simulator instead of real hardware",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Logging level (DEBUG, INFO, WARNING, ERROR)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = _parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    init_client(port=args.port, baud=args.baud, simulator=args.simulator)
    try:
        mcp.run()
    finally:
        shutdown_client()


if __name__ == "__main__":
    main()
