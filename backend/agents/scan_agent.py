"""Scan agent — deterministic telemetry hydration for the graph pipeline.

Behavior:
1. Reuse telemetry already present in ``DiagnosticState`` (common for
   ``scan_request`` bridge flow).
2. Otherwise call ``obd_scanner`` to pull VIN, DTCs, and live PIDs.
3. Route:
   - DTCs present -> ``diagnostic``
   - No DTCs but sensor/anomaly signals present -> ``sensor``
   - No telemetry -> ``END``
"""
from __future__ import annotations

import logging
import time
from typing import Any

from backend.core.interfaces.agent_interface import AgentInterface
from backend.core.state import DiagnosticState
from backend.services.vehicle_service import resolve_vehicle_model

logger = logging.getLogger("autodiag.agents.scan")


class ScanAgent(AgentInterface):
    """Read-only scan/hydration node for the LangGraph pipeline."""

    name = "scan"

    async def execute(self, state: DiagnosticState) -> DiagnosticState:
        start = time.time()

        had_dtcs = bool(state.get("dtc_codes"))
        had_pids = bool(state.get("sensor_readings"))
        had_vin = bool(state.get("vin"))
        reused_telemetry = had_dtcs or had_pids or had_vin
        scan_status = "reused"

        if not reused_telemetry:
            scanner = self.tools.get("obd_scanner")
            if scanner is None:
                scan_status = "no_scanner"
            else:
                try:
                    result = await scanner.run({"mode": "full", "scan_type": "quick"})
                except Exception as exc:  # noqa: BLE001
                    logger.warning("scan agent: obd_scanner failed: %s", exc)
                    scan_status = f"scan_error: {type(exc).__name__}"
                else:
                    scan_status = "scanned"
                    self._apply_scan_payload(state, result)

        self._hydrate_vehicle_from_vin(state)

        dtc_count = len(state.get("dtc_codes") or [])
        pid_count = len(state.get("sensor_readings") or [])
        anomaly_count = len(state.get("anomaly_flags") or [])

        if dtc_count > 0:
            next_agent = "diagnostic"
        elif anomaly_count > 0 or pid_count > 0:
            next_agent = "sensor"
        else:
            next_agent = "END"
            state.setdefault("messages", []).append(
                {
                    "role": "assistant",
                    "content": "Scan complete. No DTCs or sensor telemetry available to analyze.",
                }
            )

        state["next_agent"] = next_agent  # type: ignore[typeddict-item]
        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "scan",
                "inputs": {
                    "reused_telemetry": reused_telemetry,
                    "had_vin": had_vin,
                    "had_dtcs": had_dtcs,
                    "had_pids": had_pids,
                    "scanner_available": self.tools.get("obd_scanner") is not None,
                },
                "outputs": {
                    "scan_status": scan_status,
                    "vin_set": bool(state.get("vin")),
                    "dtc_count": dtc_count,
                    "pid_count": pid_count,
                    "anomaly_count": anomaly_count,
                    "next_agent": next_agent,
                },
            }
        )
        return state

    @staticmethod
    def _apply_scan_payload(state: DiagnosticState, payload: dict[str, Any]) -> None:
        vin = payload.get("vin")
        if isinstance(vin, str) and vin.strip():
            state["vin"] = vin.strip()

        dtcs = payload.get("dtcs")
        if isinstance(dtcs, list):
            state["dtc_codes"] = list(dtcs)

        pids = payload.get("pids")
        if isinstance(pids, list):
            state["sensor_readings"] = list(pids)

    @staticmethod
    def _hydrate_vehicle_from_vin(state: DiagnosticState) -> None:
        if state.get("vehicle_profile_id"):
            return
        vin = state.get("vin")
        if not isinstance(vin, str) or not vin.strip():
            return
        try:
            profile = resolve_vehicle_model(vin)
        except Exception as exc:  # noqa: BLE001
            logger.warning("scan agent: VIN decode failed for %s: %s", vin, exc)
            return
        state["vehicle_profile_id"] = profile.id
        state["make"] = profile.make
        state["model"] = profile.model
        state["year"] = (
            int(profile.decoded_year)
            if isinstance(profile.decoded_year, int)
            else int(profile.year_range[0])
        )
