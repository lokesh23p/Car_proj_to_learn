"""In-memory ELM327 simulator for unit tests and offline development.

Returns deterministic canned responses for a 2020 Toyota Corolla with
runtime-selectable DTCs and a small set of live PIDs. No serial port and no
hardware required. The simulator subclasses ``ELM327Client`` so that the parser
code paths in ``read_vin`` / ``read_dtcs`` / ``read_pid`` are exercised
end-to-end during tests.

Phase 3 additions
-----------------
* ``read_live_pids()`` — returns all 8 monitored PIDs in one call with
  realistic Gaussian noise, used by the 500 ms sensor streaming loop.
* Fault injection via ``inject_fault(name)`` / ``reset_fault()``:
  - ``overheat``  — coolant climbs 92 → 120 °C over 30 s
  - ``misfire``   — RPM jitter ±150, MAF drops 30 % intermittently
  - ``lean``      — short-fuel-trim ramps to +25 % over 20 s
* Runtime DTC selection via ``replace_active_dtcs()`` / ``toggle_dtc()`` with
  catalog metadata loaded from ``dtc_catalog.json``.
"""
from __future__ import annotations

import json
import logging
import random
import re
import time
from pathlib import Path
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

SIM_VOLTAGE: str = "12.4V"
SIM_PROTOCOL: str = "ISO 15765-4 (CAN 11/500)"
SIM_FREEZE_DTC: tuple[int, int] = (0x01, 0x01)

# ── DTC catalog + defaults ──────────────────────────────────────────────────

_DTC_CATALOG_PATH = Path(__file__).with_name("dtc_catalog.json")
_DTC_RE = re.compile(r"^[PCBU][0-3][0-9A-F]{3}$")
_SYSTEM_BASE = {"P": 0, "C": 4, "B": 8, "U": 12}

_DEFAULT_PRESET_ID = "default_confidence"


# ── PID metadata used by read_live_pids ─────────────────────────────────────

_PID_META: dict[str, dict[str, Any]] = {
    "RPM": {"name": "Engine RPM", "unit": "rpm"},
    "COOLANT_TEMP": {"name": "Coolant Temp", "unit": "°C"},
    "INTAKE_TEMP": {"name": "Intake Air Temp", "unit": "°C"},
    "THROTTLE": {"name": "Throttle", "unit": "%"},
    "MAF": {"name": "Mass Air Flow", "unit": "g/s"},
    "BATTERY": {"name": "Battery Voltage", "unit": "V"},
    "ENGINE_LOAD": {"name": "Engine Load", "unit": "%"},
    "FUEL_TRIM": {"name": "Short Fuel Trim", "unit": "%"},
}

# Base sensor values at idle
_BASE: dict[str, float] = {
    "RPM": 750.0,
    "COOLANT_TEMP": 92.0,
    "INTAKE_TEMP": 35.0,
    "THROTTLE": 15.3,
    "MAF": 4.0,
    "BATTERY": 12.4,
    "ENGINE_LOAD": 25.0,
    "FUEL_TRIM": 0.0,
}

# Gaussian noise σ per PID
_NOISE_SIGMA: dict[str, float] = {
    "RPM": 12.0,
    "COOLANT_TEMP": 0.4,
    "INTAKE_TEMP": 0.3,
    "THROTTLE": 0.5,
    "MAF": 0.08,
    "BATTERY": 0.02,
    "ENGINE_LOAD": 0.6,
    "FUEL_TRIM": 0.4,
}


def _vin_response() -> str:
    payload = " ".join(f"{ord(c):02X}" for c in SIM_VIN)
    return f"49 02 01 {payload}"


def _normalize_dtc_code(code: str) -> str:
    code_u = str(code or "").strip().upper()
    if not _DTC_RE.fullmatch(code_u):
        raise ValueError(
            "invalid DTC code "
            f"'{code}'. Expected SAE shape like P0101/C1234/B0020/U0100."
        )
    return code_u


def _encode_dtc(code: str) -> tuple[int, int]:
    """Encode a 5-character DTC string into two bytes."""
    code_u = _normalize_dtc_code(code)
    letter = code_u[0]
    d1 = int(code_u[1], 16)
    d2 = int(code_u[2], 16)
    d3 = int(code_u[3], 16)
    d4 = int(code_u[4], 16)

    hi_nibble = _SYSTEM_BASE[letter] + d1
    b1 = (hi_nibble << 4) | d2
    b2 = (d3 << 4) | d4
    return b1, b2


def _build_mode_dtc_response(mode_response: int, codes: list[str]) -> str:
    parts: list[str] = [f"{mode_response:02X}"]
    for code in codes:
        b1, b2 = _encode_dtc(code)
        parts.append(f"{b1:02X}")
        parts.append(f"{b2:02X}")
    return " ".join(parts)


def _load_dtc_catalog() -> tuple[
    list[dict[str, Any]],
    dict[str, dict[str, Any]],
    list[dict[str, Any]],
]:
    """Load and validate the simulator DTC catalog JSON."""
    payload = json.loads(_DTC_CATALOG_PATH.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("dtc_catalog.json must contain a JSON object")

    raw = payload.get("dtcs", [])
    if not isinstance(raw, list):
        raise ValueError("dtc_catalog.json field 'dtcs' must be an array")

    out: list[dict[str, Any]] = []
    by_code: dict[str, dict[str, Any]] = {}

    for item in raw:
        if not isinstance(item, dict):
            continue
        code = _normalize_dtc_code(str(item.get("code") or ""))
        if code in by_code:
            raise ValueError(f"Duplicate DTC in catalog: {code}")

        severity = str(item.get("severity") or "medium").strip().lower()
        if severity not in {"critical", "high", "medium", "low"}:
            severity = "medium"

        default_status = str(item.get("default_status") or "stored").strip().lower()
        if default_status not in {"stored", "pending"}:
            default_status = "stored"

        tags_raw = item.get("tags", [])
        tags = [str(t) for t in tags_raw] if isinstance(tags_raw, list) else []

        record = {
            "code": code,
            "description": str(item.get("description") or ""),
            "severity": severity,
            "default_status": default_status,
            "tags": tags,
        }
        out.append(record)
        by_code[code] = record

    presets = _load_dtc_presets(payload.get("presets", []), by_code)
    return out, by_code, presets


def _load_dtc_presets(
    raw: Any,
    dtc_meta_by_code: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Normalize and validate curated simulator DTC presets."""
    if not isinstance(raw, list):
        raise ValueError("dtc_catalog.json field 'presets' must be an array")

    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue

        preset_id = str(item.get("id") or "").strip()
        if not preset_id:
            raise ValueError("DTC preset is missing id")
        if preset_id in seen_ids:
            raise ValueError(f"Duplicate DTC preset id: {preset_id}")
        seen_ids.add(preset_id)

        raw_selection = item.get("selection", [])
        if not isinstance(raw_selection, list) or not raw_selection:
            raise ValueError(f"DTC preset '{preset_id}' selection must be a non-empty array")

        selection: list[dict[str, Any]] = []
        seen_codes: set[str] = set()
        for entry in raw_selection:
            if not isinstance(entry, dict):
                continue
            code = _normalize_dtc_code(str(entry.get("code") or ""))
            if code not in dtc_meta_by_code:
                raise ValueError(f"DTC preset '{preset_id}' references unknown DTC '{code}'")
            if code in seen_codes:
                raise ValueError(f"DTC preset '{preset_id}' contains duplicate DTC '{code}'")
            seen_codes.add(code)

            statuses_raw = entry.get("statuses", [])
            if not isinstance(statuses_raw, list) or not statuses_raw:
                raise ValueError(f"DTC preset '{preset_id}' DTC '{code}' statuses must be non-empty")

            statuses: list[str] = []
            for status in statuses_raw:
                status_u = str(status or "").strip().lower()
                if status_u not in {"stored", "pending"}:
                    raise ValueError(
                        f"DTC preset '{preset_id}' DTC '{code}' has invalid status '{status}'"
                    )
                if status_u not in statuses:
                    statuses.append(status_u)

            selection.append({"code": code, "statuses": statuses})

        out.append(
            {
                "id": preset_id,
                "label": str(item.get("label") or preset_id),
                "description": str(item.get("description") or ""),
                "confidence_hint": str(item.get("confidence_hint") or ""),
                "selection": selection,
            }
        )

    if not any(row["id"] == _DEFAULT_PRESET_ID for row in out):
        raise ValueError(f"DTC presets must include '{_DEFAULT_PRESET_ID}'")
    return out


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

        self._dtc_catalog, self._dtc_meta_by_code, self._dtc_presets = _load_dtc_catalog()
        self._active_stored: list[str] = []
        self._active_pending: list[str] = []
        self.reset_active_dtcs()

    # ── DTC catalog + active selection ─────────────────────────────────────

    def get_dtc_catalog(self) -> list[dict[str, Any]]:
        """Return a copy of the static DTC catalog (no active flags)."""
        return [dict(row) for row in self._dtc_catalog]

    def get_dtc_presets(self) -> list[dict[str, Any]]:
        """Return curated simulator DTC presets."""
        return [
            {
                **row,
                "selection": [
                    {"code": item["code"], "statuses": list(item["statuses"])}
                    for item in row["selection"]
                ],
            }
            for row in self._dtc_presets
        ]

    def get_active_dtcs(self) -> dict[str, list[str]]:
        """Return active DTCs grouped by OBD status."""
        return {
            "stored": list(self._active_stored),
            "pending": list(self._active_pending),
        }

    def get_active_preset_id(self) -> str | None:
        """Return the selected preset id when active DTCs exactly match one."""
        active_stored = set(self._active_stored)
        active_pending = set(self._active_pending)
        for preset in self._dtc_presets:
            stored: set[str] = set()
            pending: set[str] = set()
            for item in preset["selection"]:
                code = str(item["code"])
                statuses = set(item["statuses"])
                if "stored" in statuses:
                    stored.add(code)
                if "pending" in statuses:
                    pending.add(code)
            if stored == active_stored and pending == active_pending:
                return str(preset["id"])
        return None

    def get_dtc_catalog_with_active(self) -> list[dict[str, Any]]:
        """Return catalog entries decorated with active runtime selection."""
        out: list[dict[str, Any]] = []
        stored_set = set(self._active_stored)
        pending_set = set(self._active_pending)

        for row in self._dtc_catalog:
            code = str(row["code"])
            active_statuses: list[str] = []
            if code in stored_set:
                active_statuses.append("stored")
            if code in pending_set:
                active_statuses.append("pending")
            out.append(
                {
                    **row,
                    "active_statuses": active_statuses,
                    "is_active": bool(active_statuses),
                }
            )
        return out

    def replace_active_dtcs(
        self,
        stored_codes: list[str],
        pending_codes: list[str],
    ) -> dict[str, list[str]]:
        """Replace runtime-active DTC selection for Mode 03 and Mode 07."""
        stored: list[str] = []
        for code in stored_codes:
            norm = _normalize_dtc_code(code)
            if norm not in self._dtc_meta_by_code:
                raise ValueError(f"DTC '{norm}' is not present in simulator catalog")
            if norm not in stored:
                stored.append(norm)

        pending: list[str] = []
        for code in pending_codes:
            norm = _normalize_dtc_code(code)
            if norm not in self._dtc_meta_by_code:
                raise ValueError(f"DTC '{norm}' is not present in simulator catalog")
            if norm not in pending:
                pending.append(norm)

        self._active_stored = stored
        self._active_pending = pending
        log.info(
            "simulator: replaced active DTCs stored=%s pending=%s",
            self._active_stored,
            self._active_pending,
        )
        return self.get_active_dtcs()

    def reset_active_dtcs(self) -> dict[str, list[str]]:
        """Reset runtime DTC selection to simulator defaults."""
        default = next(row for row in self._dtc_presets if row["id"] == _DEFAULT_PRESET_ID)
        stored: list[str] = []
        pending: list[str] = []
        for item in default["selection"]:
            code = str(item["code"])
            statuses = set(item["statuses"])
            if "stored" in statuses:
                stored.append(code)
            if "pending" in statuses:
                pending.append(code)
        return self.replace_active_dtcs(stored, pending)

    def toggle_dtc(self, code: str, status: str, enabled: bool) -> dict[str, list[str]]:
        """Toggle one code ON/OFF for a given status bucket."""
        norm = _normalize_dtc_code(code)
        if norm not in self._dtc_meta_by_code:
            raise ValueError(f"DTC '{norm}' is not present in simulator catalog")

        status_u = str(status or "").strip().lower()
        if status_u not in {"stored", "pending"}:
            raise ValueError("status must be 'stored' or 'pending'")

        target = self._active_stored if status_u == "stored" else self._active_pending
        if enabled:
            if norm not in target:
                target.append(norm)
        else:
            target[:] = [c for c in target if c != norm]

        log.info("simulator: toggle DTC code=%s status=%s enabled=%s", norm, status_u, enabled)
        return self.get_active_dtcs()

    def get_active_dtc_records(self) -> list[dict[str, Any]]:
        """Return bridge-facing active DTC records with metadata."""
        out: list[dict[str, Any]] = []
        seen: set[str] = set()

        for code in self._active_stored:
            meta = self._dtc_meta_by_code.get(code, {})
            out.append(
                {
                    "code": code,
                    "description": str(meta.get("description") or ""),
                    "severity": str(meta.get("severity") or "medium"),
                    "pending": False,
                    "permanent": False,
                    "status": "stored",
                }
            )
            seen.add(code)

        for code in self._active_pending:
            if code in seen:
                continue
            meta = self._dtc_meta_by_code.get(code, {})
            out.append(
                {
                    "code": code,
                    "description": str(meta.get("description") or ""),
                    "severity": str(meta.get("severity") or "medium"),
                    "pending": True,
                    "permanent": False,
                    "status": "pending",
                }
            )
            seen.add(code)

        return out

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
            return _build_mode_dtc_response(0x43, self._active_stored)
        if cmd_u == "07":
            return _build_mode_dtc_response(0x47, self._active_pending)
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
            ``overheat``  — coolant climbs 92 → 120 °C over 5 s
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
        elapsed = time.monotonic() - self._fault_start if self._fault_mode else 0.0
        g = self._rng.gauss

        values: dict[str, float] = {}
        for pid, base in _BASE.items():
            values[pid] = base + g(0.0, _NOISE_SIGMA[pid])

        # ── fault overlays ────────────────────────────────────────────────
        if self._fault_mode == "overheat":
            # Coolant climbs linearly 92 → 120 °C over 5 s (demo speed)
            ramp = min(elapsed / 5.0, 1.0)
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
        values["RPM"] = max(0.0, round(values["RPM"], 1))
        values["COOLANT_TEMP"] = round(max(40.0, min(140.0, values["COOLANT_TEMP"])), 1)
        values["INTAKE_TEMP"] = round(max(0.0, min(100.0, values["INTAKE_TEMP"])), 1)
        values["THROTTLE"] = round(max(0.0, min(100.0, values["THROTTLE"])), 1)
        values["MAF"] = round(max(0.0, values["MAF"]), 2)
        values["BATTERY"] = round(max(8.0, min(18.0, values["BATTERY"])), 2)
        values["ENGINE_LOAD"] = round(max(0.0, min(100.0, values["ENGINE_LOAD"])), 1)
        values["FUEL_TRIM"] = round(max(-40.0, min(40.0, values["FUEL_TRIM"])), 1)

        return values

    def pid_meta(self) -> dict[str, dict[str, Any]]:
        """Return the display metadata dict for all streamed PIDs."""
        return _PID_META
