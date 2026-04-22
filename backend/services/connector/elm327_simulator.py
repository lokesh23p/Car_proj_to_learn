"""In-memory ELM327 simulator for unit tests and offline development.

Returns deterministic canned responses for a 2020 Toyota Corolla with
three stored DTCs and a small set of live PIDs. No serial port and no
hardware required. The simulator subclasses ``ELM327Client`` so that the
parser code paths in ``read_vin`` / ``read_dtcs`` / ``read_pid`` are
exercised end-to-end during tests.

Phase 3 additions
-----------------
* ``read_live_pids()`` — returns all 8 monitored PIDs in one call with
  realistic Gaussian noise, used by the 500 ms sensor streaming loop.
* Fault injection via ``inject_fault(name)`` / ``reset_fault()``:
  - ``overheat``  — coolant climbs 92 → 120 °C over 30 s
  - ``misfire``   — RPM jitter ±150, MAF drops 30 % intermittently
  - ``lean``      — short-fuel-trim ramps to +25 % over 20 s
"""
from __future__ import annotations

import logging
import math
import random
import time
from typing import Any

from .elm327_client import ELM327Client

log = logging.getLogger(__name__)


SIM_VIN: str = "GNDEV0000A0000001"

# Mode 01 PID → raw response data bytes. Decoded values:
#   0C → ((0x0B*256)+0xB8)/4 = 750.0 rpm
#   05 → 0x84 - 40           = 92 °C coolant temp
#   0F → 0x4B - 40           = 35 °C intake air temp
#   11 → 0x27 * 100 / 255    ≈ 15.29 % throttle position
#   04 → 0x40 * 100 / 255    ≈ 25.1 % engine load
#   10 → 0x01 0x90 / 100     =  4.0 g/s MAF
#   42 → 0x30 0x8C / 1000    = 12.428 V battery
SIM_PIDS: dict[str, list[int]] = {
    "04": [0x40],
    "05": [0x84],
    "0C": [0x0B, 0xB8],
    "0F": [0x4B],
    "10": [0x01, 0x90],
    "11": [0x27],
    "42": [0x30, 0x8C],
}

# Mode 03 stored: P0301, P0303, P0171
SIM_DTCS_STORED: str = "43 03 01 03 03 01 71"

# Mode 07 pending: P0303 only
SIM_DTCS_PENDING: str = "47 03 03"

SIM_VOLTAGE: str = "12.4V"
SIM_PROTOCOL: str = "ISO 15765-4 (CAN 11/500)"
SIM_FREEZE_DTC: tuple[int, int] = (0x03, 0x01)

# ── PID metadata used by read_live_pids ─────────────────────────────────────

_PID_META: dict[str, dict[str, Any]] = {
    "RPM":          {"name": "Engine RPM",       "unit": "rpm"},
    "COOLANT_TEMP": {"name": "Coolant Temp",      "unit": "°C"},
    "INTAKE_TEMP":  {"name": "Intake Air Temp",   "unit": "°C"},
    "THROTTLE":     {"name": "Throttle",          "unit": "%"},
    "MAF":          {"name": "Mass Air Flow",     "unit": "g/s"},
    "BATTERY":      {"name": "Battery Voltage",   "unit": "V"},
    "ENGINE_LOAD":  {"name": "Engine Load",       "unit": "%"},
    "FUEL_TRIM":    {"name": "Short Fuel Trim",   "unit": "%"},
}

# Base sensor values at idle
_BASE: dict[str, float] = {
    "RPM":          750.0,
    "COOLANT_TEMP":  92.0,
    "INTAKE_TEMP":   35.0,
    "THROTTLE":      15.3,
    "MAF":            4.0,
    "BATTERY":       12.4,
    "ENGINE_LOAD":   25.0,
    "FUEL_TRIM":      0.0,
}

# Gaussian noise σ per PID
_NOISE_SIGMA: dict[str, float] = {
    "RPM":          12.0,
    "COOLANT_TEMP":  0.4,
    "INTAKE_TEMP":   0.3,
    "THROTTLE":      0.5,
    "MAF":           0.08,
    "BATTERY":       0.02,
    "ENGINE_LOAD":   0.6,
    "FUEL_TRIM":     0.4,
}


def _vin_response() -> str:
    payload = " ".join(f"{ord(c):02X}" for c in SIM_VIN)
    return f"49 02 01 {payload}"


class ELM327Simulator(ELM327Client):
    """ELM327Client that bypasses serial I/O and serves canned replies.

    All public methods (``read_vin``, ``read_dtcs``, ``read_pending_dtcs``,
    ``read_pid``, ``disconnect``) are inherited unchanged — only ``_open``
    and ``_cmd`` are overridden, so the inherited parsers run for real.

    Phase 3: also exposes ``read_live_pids()`` and ``inject_fault()`` for
    the 500 ms sensor-streaming background task.
    """

    def __init__(self, port: str = "SIM", baud: int = 38400) -> None:
        self.port = port
        self.baud = baud
        self.timeout = 0.0
        self._serial = None
        self.command_log: list[str] = []
        self._initialized = False
        self._rng = random.Random()
        self._fault_mode: str | None = None
        self._fault_start: float = 0.0

    # ── ELM327 protocol layer (unchanged from Phase 2) ──────────────────────

    def _open(self) -> None:  # pragma: no cover - intentionally a no-op
        pass

    def _init_adapter(self) -> None:
        for cmd in ("ATZ", "ATE0", "ATL0", "ATS0", "ATH1", "ATSP0"):
            self._cmd(cmd)
        self._initialized = True

    def _cmd(self, cmd: str) -> str:
        self.command_log.append(cmd)
        cmd_u = cmd.strip().upper()
        if cmd_u == "ATZ":
            return "ELM327 v1.5"
        if cmd_u == "ATRV":
            return SIM_VOLTAGE
        if cmd_u == "ATDP":
            return SIM_PROTOCOL
        if cmd_u.startswith("AT"):
            return "OK"
        if cmd_u == "03":
            return SIM_DTCS_STORED
        if cmd_u == "07":
            return SIM_DTCS_PENDING
        if cmd_u == "0902":
            return _vin_response()
        if cmd_u.startswith("01") and len(cmd_u) == 4:
            pid = cmd_u[2:]
            if pid in SIM_PIDS:
                data_hex = " ".join(f"{b:02X}" for b in SIM_PIDS[pid])
                return f"41 {pid} {data_hex}"
            return "NO DATA"
        if cmd_u.startswith("02") and len(cmd_u) == 6:
            pid = cmd_u[2:4]
            frame = cmd_u[4:6]
            if pid == "02":
                b1, b2 = SIM_FREEZE_DTC
                return f"42 02 {frame} {b1:02X} {b2:02X}"
            if pid in SIM_PIDS:
                data_hex = " ".join(f"{b:02X}" for b in SIM_PIDS[pid])
                return f"42 {pid} {frame} {data_hex}"
            return "NO DATA"
        return "NO DATA"

    def disconnect(self) -> None:
        self._serial = None

    # ── Fault injection ─────────────────────────────────────────────────────

    def inject_fault(self, fault_name: str) -> None:
        """Activate a named fault mode. Effects appear in ``read_live_pids``.

        Available faults:
            ``overheat``  — coolant climbs 92 → 120 °C over 30 s
            ``misfire``   — RPM jitter ±150, MAF intermittently drops 30 %
            ``lean``      — short-fuel-trim ramps to +25 % over 20 s
        """
        log.info("simulator: injecting fault '%s'", fault_name)
        self._fault_mode = fault_name
        self._fault_start = time.monotonic()

    def reset_fault(self) -> None:
        """Remove the active fault and return to normal simulation."""
        log.info("simulator: fault reset (was '%s')", self._fault_mode)
        self._fault_mode = None
        self._fault_start = 0.0

    @property
    def active_fault(self) -> str | None:
        return self._fault_mode

    # ── Live PID streaming ──────────────────────────────────────────────────

    def read_live_pids(self) -> dict[str, float]:
        """Return all 8 monitored PIDs with Gaussian noise and active faults.

        This method is optimised for the 500 ms streaming loop — it does not
        go through the ELM327 protocol layer and returns Python floats
        directly. Values are clipped to physically plausible ranges.
        """
        elapsed = (
            time.monotonic() - self._fault_start if self._fault_mode else 0.0
        )
        g = self._rng.gauss

        values: dict[str, float] = {}
        for pid, base in _BASE.items():
            values[pid] = base + g(0.0, _NOISE_SIGMA[pid])

        # ── fault overlays ────────────────────────────────────────────────
        if self._fault_mode == "overheat":
            # Coolant climbs linearly 92 → 120 °C over 30 s
            ramp = min(elapsed / 30.0, 1.0)
            values["COOLANT_TEMP"] += ramp * 28.0
            # RPM slightly unstable when overheating
            values["RPM"] += g(0.0, 20.0)

        elif self._fault_mode == "misfire":
            # RPM jitter ±150
            values["RPM"] += g(0.0, 75.0)
            # MAF intermittent drop (~30% of ticks)
            if self._rng.random() < 0.30:
                values["MAF"] *= 0.70
            # Fuel trim swings
            values["FUEL_TRIM"] += g(0.0, 4.0)

        elif self._fault_mode == "lean":
            # Short fuel trim ramps toward +25 % over 20 s
            ramp = min(elapsed / 20.0, 1.0)
            values["FUEL_TRIM"] += ramp * 25.0
            # MAF slightly elevated (engine compensating)
            values["MAF"] += ramp * 0.5

        # ── clamp to sensible ranges ───────────────────────────────────────
        values["RPM"]          = max(0.0, round(values["RPM"], 1))
        values["COOLANT_TEMP"] = round(max(40.0, min(140.0, values["COOLANT_TEMP"])), 1)
        values["INTAKE_TEMP"]  = round(max(0.0,  min(100.0, values["INTAKE_TEMP"])),  1)
        values["THROTTLE"]     = round(max(0.0,  min(100.0, values["THROTTLE"])),     1)
        values["MAF"]          = round(max(0.0,  values["MAF"]),                      2)
        values["BATTERY"]      = round(max(8.0,  min(18.0,  values["BATTERY"])),      2)
        values["ENGINE_LOAD"]  = round(max(0.0,  min(100.0, values["ENGINE_LOAD"])),  1)
        values["FUEL_TRIM"]    = round(max(-40.0, min(40.0, values["FUEL_TRIM"])),    1)

        return values

    def pid_meta(self) -> dict[str, dict[str, Any]]:
        """Return the display metadata dict for all streamed PIDs."""
        return _PID_META
