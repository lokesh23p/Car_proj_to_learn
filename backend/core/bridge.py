"""WebSocket JSON-RPC 2.0 bridge between the client and the backend.

Implements the spec strictly enough for AutoDiag's needs:

- Requests must carry ``jsonrpc == "2.0"``, ``method`` (string), and ``id``
  (number, string, or null). Notifications (no ``id``) are rejected with
  ``-32600 Invalid Request`` because every AutoDiag client call expects a
  response — see ``BRIDGE_CONTRACT.md``.
- ``params`` may be an object or absent. Arrays are rejected for clarity.
- Error codes follow the JSON-RPC 2.0 spec:
  ``-32700`` parse error, ``-32600`` invalid request, ``-32601`` method
  not found, ``-32602`` invalid params, ``-32603`` internal error.

Routing is a ``match``/``case`` over the method name. When a LangGraph
engine is installed via :func:`set_engine`, ``user_message`` and
``scan_request`` drive the five-agent diagnostic pipeline end-to-end
(supervisor → specialist → ... → END). Without an engine the handlers
fall back to the Phase 1 stubs so lower-level WS / validation tests keep
passing.

Phase 3 additions
-----------------
The WebSocket endpoint now runs two concurrent tasks tied to the
connection lifetime:

* **Receiver loop** — waits for JSON-RPC frames from the client and places
  response dicts on a shared asyncio ``send_q``.
* **Sensor stream loop** — every 500 ms reads all live PIDs from the
  ELM327 simulator, runs a lightweight threshold check, and places a
  server-push ``update_sensors`` notification on ``send_q``.
* **Drain loop** — pops messages from ``send_q`` and writes them to the
  WebSocket, guaranteeing serialised sends (Starlette WS is not
  concurrent-safe).

All three tasks are cancelled on client disconnect.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from typing import Any, Awaitable, Callable, Optional, Union

from fastapi import WebSocket, WebSocketDisconnect

try:
    from langgraph.errors import GraphRecursionError
except ImportError:  # pragma: no cover
    class GraphRecursionError(RuntimeError):  # type: ignore[no-redef]
        pass

from backend.core.ace_scheduler import get_ace_scheduler
from backend.core.event_bus import EventBus, get_event_bus
from backend.core.sensor_thresholds import (
    DEFAULT_SENSOR_THRESHOLDS,
    load_profile_thresholds,
)
from backend.core.state import DiagnosticState, empty_state
from backend.services.vehicle_service import VehicleProfile, resolve_vehicle_model
from backend.agents.sensor_agent import (
    _evaluate_threshold,
    _find_threshold_entry,
    _index_thresholds,
)

logger = logging.getLogger(__name__)

# ── session + DI hooks ────────────────────────────────────────────────────────
# AGE client and Bayesian updater are injected at startup by main.py.
# TYPE-ONLY imports kept lazy (inside functions) to avoid circular imports at
# module load time and to allow the bridge to run in stub mode without a DB.
_age_client: Any | None = None
_bayesian_updater: Any | None = None

SESSION_STORE: dict[str, dict[str, Any]] = {}

VinReader = Callable[[], Union[str, Awaitable[str]]]
DtcReader = Callable[[], Union[list[dict[str, Any]], Awaitable[list[dict[str, Any]]]]]
PidReader = Callable[[], Union[list[dict[str, Any]], Awaitable[list[dict[str, Any]]]]]

_vin_reader: Optional[VinReader] = None
_dtc_reader: Optional[DtcReader] = None
_pid_reader: Optional[PidReader] = None
_obd_error: Optional[str] = None
_engine: Any | None = None
_repair_replan_agent: Any | None = None

# ── simulator singleton (lazy) ────────────────────────────────────────────────

_simulator: Any | None = None  # ELM327Simulator — typed as Any to avoid circular


def _get_simulator() -> Any:
    """Return the process-level ELM327Simulator singleton."""
    global _simulator
    if _simulator is None:
        from backend.services.connector.elm327_simulator import ELM327Simulator
        _simulator = ELM327Simulator()
    return _simulator


def get_simulator() -> Any:
    """Public accessor for the process-level ELM327 simulator singleton."""
    return _get_simulator()


def _kg_bypass_enabled() -> bool:
    """Return True when knowledge-graph writes are explicitly disabled."""
    return (
        os.getenv(
            "AUTODIAG_BYPASS_KNOWLEDGE_GRAPH",
            os.getenv("AUTODIAG_DISABLE_KNOWLEDGE_GRAPH", "0"),
        )
        .strip()
        .lower()
        in {"1", "true", "yes", "on"}
    )


def _runtime_troubleshoot_enabled() -> bool:
    return (
        os.getenv("AUTODIAG_RUNTIME_TROUBLESHOOT", "0").strip().lower()
        in {"1", "true", "yes", "on"}
    )


def inject_simulator_fault(fault_name: str) -> None:
    """Activate a named fault on the simulator (called by the debug endpoint)."""
    _get_simulator().inject_fault(fault_name)


def reset_simulator_fault() -> None:
    """Remove the active fault from the simulator."""
    _get_simulator().reset_fault()


def get_simulator_status() -> dict[str, Any]:
    sim = _get_simulator()
    return {
        "active_fault": sim.active_fault,
        "active_dtcs": sim.get_active_dtcs(),
    }


def get_simulator_dtc_catalog() -> dict[str, Any]:
    """Return DTC catalog + active runtime selection for debug UIs."""
    sim = _get_simulator()
    return {
        "catalog": sim.get_dtc_catalog_with_active(),
        "presets": sim.get_dtc_presets(),
        "active_dtcs": sim.get_active_dtcs(),
        "active_preset_id": sim.get_active_preset_id(),
    }


def replace_simulator_dtc_selection(
    stored_codes: list[str], pending_codes: list[str]
) -> dict[str, Any]:
    """Replace active simulator DTCs for Mode 03 (stored) and Mode 07 (pending)."""
    sim = _get_simulator()
    active = sim.replace_active_dtcs(stored_codes, pending_codes)
    return {
        "catalog": sim.get_dtc_catalog_with_active(),
        "presets": sim.get_dtc_presets(),
        "active_dtcs": active,
        "active_preset_id": sim.get_active_preset_id(),
    }


def toggle_simulator_dtc(code: str, status: str, enabled: bool) -> dict[str, Any]:
    """Toggle one simulator DTC ON/OFF in the requested status bucket."""
    sim = _get_simulator()
    active = sim.toggle_dtc(code, status, enabled)
    return {
        "catalog": sim.get_dtc_catalog_with_active(),
        "presets": sim.get_dtc_presets(),
        "active_dtcs": active,
        "active_preset_id": sim.get_active_preset_id(),
    }


# ── streaming thresholds ──────────────────────────────────────────────────────

# The simulator streams friendly names, while vehicle profiles define thresholds
# against SAE Mode 01 PID codes. Keep the stream translation separate from the
# threshold source so profile YAML remains the source of truth.
_STREAM_PID_TO_PROFILE_PID: dict[str, str] = {
    "ENGINE_LOAD": "04",
    "COOLANT_TEMP": "05",
    "FUEL_TRIM": "06",
    "RPM": "0C",
    "INTAKE_TEMP": "0F",
    "MAF": "10",
    "THROTTLE": "11",
    "BATTERY": "42",
}
_STREAM_THRESHOLDS_SESSION_KEY = "stream_thresholds"
_STREAM_THRESHOLDS_PROFILE_KEY = "_stream_thresholds_profile_id"


def _stream_thresholds_for_session(session: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return cached stream thresholds for the session's active profile."""
    profile_id = str(session.get("vehicle_profile_id") or "")
    cached_profile_id = session.get(_STREAM_THRESHOLDS_PROFILE_KEY)
    cached_thresholds = session.get(_STREAM_THRESHOLDS_SESSION_KEY)
    if cached_profile_id == profile_id and isinstance(cached_thresholds, dict):
        return cached_thresholds

    if not profile_id:
        logger.warning("Using default thresholds — no vehicle profile loaded")
        thresholds = DEFAULT_SENSOR_THRESHOLDS
    else:
        thresholds = load_profile_thresholds(profile_id)

    session[_STREAM_THRESHOLDS_PROFILE_KEY] = profile_id
    session[_STREAM_THRESHOLDS_SESSION_KEY] = thresholds
    return thresholds


def _evaluate_stream_thresholds(
    pids: dict[str, float],
    session: dict[str, Any],
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Return warning-or-worse stream PIDs and critical alerts by stream PID."""
    from backend.services.connector.elm327_simulator import _PID_META

    thresholds = _stream_thresholds_for_session(session)
    if not thresholds:
        return [], {}

    by_pid, by_name = _index_thresholds(thresholds)
    anomaly_flags: list[str] = []
    critical_alerts: dict[str, dict[str, Any]] = {}

    for stream_pid, value in pids.items():
        meta = _PID_META.get(stream_pid, {})
        reading = {
            "pid": _STREAM_PID_TO_PROFILE_PID.get(stream_pid, stream_pid),
            "name": meta.get("name", stream_pid),
            "value": value,
            "unit": meta.get("unit", ""),
        }
        entry = _find_threshold_entry(reading, by_pid, by_name)
        if entry is None:
            continue
        anomaly = _evaluate_threshold(reading, float(value), entry)
        if anomaly is None:
            continue
        anomaly_flags.append(stream_pid)
        if anomaly.get("severity") == "critical":
            unit = str(anomaly.get("unit") or meta.get("unit") or "")
            name = str(anomaly.get("name") or meta.get("name") or stream_pid)
            critical_alerts[stream_pid] = {
                "id": stream_pid,
                "pid": stream_pid,
                "sensor_name": name,
                "value": float(value),
                "threshold": float(anomaly.get("threshold") or value),
                "unit": unit,
                "band": anomaly.get("band"),
                "timestamp": time.time(),
                "message": _critical_alert_label(name, float(value), unit),
            }

    return anomaly_flags, critical_alerts


def _critical_alert_label(name: str, value: float, unit: str) -> str:
    return f"{name} {value:.1f}{unit} (critical)"


def _log_new_stream_critical_alerts(
    session: dict[str, Any],
    critical_alerts_by_pid: dict[str, dict[str, Any]],
    new_crit_pids: set[str],
) -> None:
    audit_log = session.setdefault("audit_log", [])
    for pid in sorted(new_crit_pids):
        alert = critical_alerts_by_pid.get(pid)
        if not alert:
            continue
        audit_log.append(
            {
                "timestamp": time.time(),
                "agent": "sensor_stream",
                "action": "critical_alert",
                "inputs": {"pid": pid},
                "outputs": {
                    "pid": pid,
                    "sensor_name": alert.get("sensor_name"),
                    "value": alert.get("value"),
                    "threshold": alert.get("threshold"),
                    "unit": alert.get("unit"),
                    "band": alert.get("band"),
                },
            }
        )


def _check_stream_thresholds(
    pids: dict[str, float],
    session: dict[str, Any],
) -> tuple[list[str], list[str]]:
    """Return (anomaly_pid_list, critical_alert_strings).

    anomaly_pid_list — PIDs above warning or critical level.
    critical_alert_strings — human-readable strings for newly-critical PIDs
        (caller is responsible for deduplication across ticks).
    """
    anomaly_flags, critical_alerts = _evaluate_stream_thresholds(pids, session)
    return anomaly_flags, [
        str(alert.get("message") or _critical_alert_label(
            str(alert.get("sensor_name") or pid),
            float(alert.get("value") or 0),
            str(alert.get("unit") or ""),
        ))
        for pid, alert in critical_alerts.items()
    ]


# ── sensor stream background task ─────────────────────────────────────────────

async def _sensor_stream_loop(
    send_q: "asyncio.Queue[dict[str, Any] | None]",
    session_id_ref: dict[str, str] | None = None,
    interval: float = 0.5,
) -> None:
    """Push ``update_sensors`` notifications every ``interval`` seconds.

    Runs as a background task for each connected WebSocket client. Cancelled
    automatically when the client disconnects.
    """
    from backend.services.connector.elm327_simulator import _PID_META

    sim = _get_simulator()
    prev_crit_pids: set[str] = set()

    while True:
        await asyncio.sleep(interval)

        try:
            raw_pids = sim.read_live_pids()
        except Exception as exc:  # noqa: BLE001
            logger.warning("sensor stream: read_live_pids failed: %s", exc)
            continue

        ts = time.time()
        session_id = (session_id_ref or {}).get("session_id", "default")
        session = get_session(session_id)
        anomaly_flags, critical_alerts_by_pid = _evaluate_stream_thresholds(
            raw_pids,
            session,
        )

        # Only emit a chat alert when a PID *enters* critical state
        current_crit = set(critical_alerts_by_pid)
        new_crit_pids = current_crit - prev_crit_pids
        prev_crit_pids = current_crit
        _log_new_stream_critical_alerts(session, critical_alerts_by_pid, new_crit_pids)

        # Build chat alerts only for newly-critical PIDs
        critical_alerts = [
            str(critical_alerts_by_pid[pid].get("message") or "")
            for pid in raw_pids
            if pid in new_crit_pids and pid in critical_alerts_by_pid
        ]

        pid_readings = [
            {
                "pid": pid,
                "name": _PID_META.get(pid, {}).get("name", pid),
                "value": value,
                "unit": _PID_META.get(pid, {}).get("unit", ""),
                "timestamp": ts,
            }
            for pid, value in raw_pids.items()
        ]

        await send_q.put(
            {
                "jsonrpc": "2.0",
                "method": "update_sensors",
                "params": {
                    "pids": pid_readings,
                    "anomaly_flags": anomaly_flags,
                    "critical_alerts": critical_alerts,
                    "critical_alert_details": [
                        critical_alerts_by_pid[pid]
                        for pid in raw_pids
                        if pid in critical_alerts_by_pid
                    ],
                    "timestamp": ts,
                },
            }
        )


# ── dependency injection ──────────────────────────────────────────────────────

def set_vin_reader(reader: Optional[VinReader]) -> None:
    global _vin_reader
    _vin_reader = reader


def set_dtc_reader(reader: Optional[DtcReader]) -> None:
    global _dtc_reader
    _dtc_reader = reader


def set_pid_reader(reader: Optional[PidReader]) -> None:
    global _pid_reader
    _pid_reader = reader


def set_obd_error(error: Optional[str]) -> None:
    global _obd_error
    _obd_error = error


def set_engine(engine: Any | None) -> None:
    global _engine
    _engine = engine


def get_engine() -> Any | None:
    return _engine


def set_repair_replan_agent(agent: Any | None) -> None:
    global _repair_replan_agent
    _repair_replan_agent = agent


def get_repair_replan_agent() -> Any | None:
    return _repair_replan_agent


def set_age_client(client: Any | None, updater: Any | None) -> None:
    global _age_client, _bayesian_updater
    _age_client = client
    _bayesian_updater = updater


def get_age_client() -> Any | None:
    return _age_client


def get_session(session_id: str) -> dict[str, Any]:
    return SESSION_STORE.setdefault(session_id, {})


def get_reader_status() -> dict[str, bool]:
    return {
        "vin_reader_set": _vin_reader is not None,
        "dtc_reader_set": _dtc_reader is not None,
        "pid_reader_set": _pid_reader is not None,
        "engine_set": _engine is not None,
    }


# ── JSON-RPC 2.0 error codes ──────────────────────────────────────────────────

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

KNOWN_METHODS = frozenset({
    "user_message",
    "scan_request",
    "part_selected",
    "feedback",
    "confirmation_response",
    "start_repair_workflow",
    "step_outcome",
    "repair_completed",
    "list_pending_reviews",
    "submit_skill_review",
    "promote_skill_version",
})


def _error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "error": err, "id": req_id}


def _result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "result": result, "id": req_id}


def validate_request(raw: Any) -> tuple[bool, dict[str, Any] | None]:
    if not isinstance(raw, dict):
        return False, _error(None, INVALID_REQUEST, "request must be a JSON object")
    req_id = raw.get("id")
    if raw.get("jsonrpc") != "2.0":
        return False, _error(req_id, INVALID_REQUEST, "jsonrpc must be '2.0'")
    if "method" not in raw or not isinstance(raw["method"], str):
        return False, _error(req_id, INVALID_REQUEST, "method must be a string")
    if "id" not in raw:
        return False, _error(None, INVALID_REQUEST, "id is required (notifications not supported)")
    if not isinstance(req_id, (str, int)) and req_id is not None:
        return False, _error(None, INVALID_REQUEST, "id must be string, number, or null")
    params = raw.get("params", {})
    if not isinstance(params, dict):
        return False, _error(req_id, INVALID_PARAMS, "params must be an object")
    return True, None


# ── engine helpers ────────────────────────────────────────────────────────────

def _diagnostic_state(session_id: str) -> DiagnosticState:
    session = get_session(session_id)
    state = session.get("diagnostic_state")
    if state is None:
        state = empty_state(session_id)
        if "vehicle_profile_id" in session:
            state["vehicle_profile_id"] = session["vehicle_profile_id"]
        if "vin" in session:
            state["vin"] = session["vin"]
        vehicle = session.get("vehicle") or {}
        for key in ("make", "model", "year"):
            if key in vehicle:
                state[key] = vehicle[key]  # type: ignore[literal-required]
        session["diagnostic_state"] = state
    return state


async def _maybe_write_traces(session_id: str, state: DiagnosticState) -> None:
    """Persist DecisionTrace nodes for any new diagnoses in *state*.

    Runs after every engine invoke. Idempotent: diagnoses already in
    ``state['diagnosis_traces']`` are skipped. No-op when the AGE client is
    not configured (fail-soft).
    """
    if _kg_bypass_enabled() or _age_client is None:
        return
    from backend.knowledge_graph.decision_trace import create_trace

    existing: dict[str, Any] = dict(state.get("diagnosis_traces") or {})
    dtc_codes: list[str] = [
        str(d.get("code"))
        for d in (state.get("dtc_codes") or [])
        if d.get("code")
    ]
    primary_dtc = dtc_codes[0] if dtc_codes else None

    for diag in (state.get("diagnoses") or []):
        diag_id = diag.get("id")
        if not diag_id or diag_id in existing:
            continue
        try:
            make = state.get("make") or ""
            model = state.get("model") or ""
            vc = f"{make}/{model}" if make and model else "unknown"
            trace_id = await create_trace(_age_client, session_id, diag, dtc_codes, vehicle_class=vc)
            existing[diag_id] = {
                "trace_id": trace_id,
                "primary_dtc": primary_dtc,
                "root_cause_part_uid": diag.get("root_cause_part_uid") or (
                    diag.get("affected_part_uids") or [None]
                )[0],
                "dtc_codes": dtc_codes,
            }
        except Exception as exc:  # noqa: BLE001 — fail-soft
            logger.warning("_maybe_write_traces: trace creation failed for %s: %s", diag_id, exc)

    state["diagnosis_traces"] = existing  # type: ignore[typeddict-item]


def _drain_pending_commands(state: DiagnosticState) -> list[dict[str, Any]]:
    commands = state.get("pending_commands") or []  # type: ignore[typeddict-item]
    if commands:
        state["pending_commands"] = []  # type: ignore[typeddict-item]
    return list(commands)


def _last_assistant_message(state: DiagnosticState) -> dict[str, Any] | None:
    for msg in reversed(state.get("messages") or []):
        if isinstance(msg, dict) and msg.get("role") == "assistant":
            return msg
    return None


def _fallback_ai_text(
    diagnoses: list[dict[str, Any]],
    repair_steps: list[dict[str, Any]],
    next_agent: Any,
    rul_estimates: list[dict[str, Any]] | None = None,
) -> str:
    """Build deterministic assistant text when no LLM-authored message exists."""
    if rul_estimates:
        visible = [
            e for e in rul_estimates if float(e.get("confidence", 0.0) or 0.0) >= 0.60
        ]
        if visible:
            weakest = min(visible, key=lambda e: float(e.get("health_score", 1.0) or 1.0))
            return (
                f"RUL forecast updated for {len(visible)} component"
                f"{'' if len(visible) == 1 else 's'}. "
                f"Lowest health: {weakest.get('component', 'component')} "
                f"at {float(weakest.get('health_score', 0.0) or 0.0) * 100:.0f}%."
            )
    if diagnoses:
        top = diagnoses[0]
        summary = (
            str(top.get("cause") or top.get("summary") or "analysis available").strip()
        )
        confidence = float(top.get("confidence", 0.0) or 0.0)
        action = str(top.get("recommended_action") or "").strip()
        text = (
            f"Fallback analysis: {summary} "
            f"(confidence {confidence:.2f})."
        )
        if action:
            text += f" Recommended next action: {action}"
        return text
    if repair_steps:
        first = repair_steps[0]
        instruction = str(first.get("instruction") or "").strip()
        if instruction:
            return (
                f"Fallback repair workflow prepared with {len(repair_steps)} steps. "
                f"Start with step 1: {instruction}"
            )
        return f"Fallback repair workflow prepared with {len(repair_steps)} steps."
    if str(next_agent) == "END":
        return "Fallback mode: no additional actions were produced for this request."
    return (
        "Fallback mode active: engine completed deterministically but no narrative "
        "assistant text was produced."
    )


def _build_ai_response(state: DiagnosticState) -> dict[str, Any]:
    assistant = _last_assistant_message(state) or {}
    diagnoses = state.get("diagnoses") or []
    top = diagnoses[0] if diagnoses else None
    repair_steps = state.get("repair_steps") or []
    rul_estimates = state.get("rul_estimates") or []
    text = str(assistant.get("content") or "").strip()
    if not text:
        text = _fallback_ai_text(
            diagnoses, repair_steps, state.get("next_agent"), rul_estimates
        )
    return {
        "text": text,
        "confidence": float(top.get("confidence", 0.0)) if top else 0.0,
        "diagnoses": [
            {
                "id": d.get("id"),
                "summary": d.get("cause") or d.get("summary", ""),
                "confidence": d.get("confidence"),
                "affectedPartUids": d.get("affected_part_uids") or [],
                "rootCausePartUid": d.get("root_cause_part_uid") or (
                    d.get("affected_part_uids") or [None]
                )[0],
                "severity": d.get("severity", "medium"),
                "evidence": d.get("evidence") or [],
                "alternatives": d.get("alternatives") or [],
                "recommendedAction": d.get("recommended_action") or "",
                "safetyCritical": bool(d.get("safety_critical", False)),
            }
            for d in diagnoses
        ],
        "citations": assistant.get("citations") or [],
        "repair_steps": repair_steps,
        "rul_estimates": rul_estimates,
        "next_agent": state.get("next_agent"),
    }


def _normalize_dtcs(raw_dtcs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize raw DTCs into the client-facing DetectedDTC shape.

    Client expects:
      { code, description, severity, status, affectedPartUids }
    """

    def _severity(raw: Any) -> str:
        s = str(raw or "").strip().lower()
        if s in {"critical", "high", "medium", "low"}:
            return s
        if s in {"warning", "warn"}:
            return "medium"
        if s in {"info", "informational"}:
            return "low"
        return "medium"

    def _status(d: dict[str, Any]) -> str:
        s = str(d.get("status") or "").strip().lower()
        if s in {"stored", "pending", "permanent"}:
            return s
        if bool(d.get("permanent", False)):
            return "permanent"
        if bool(d.get("pending", False)):
            return "pending"
        return "stored"

    normalized: list[dict[str, Any]] = []
    for d in raw_dtcs or []:
        if not isinstance(d, dict):
            continue
        code = str(d.get("code") or "").strip().upper()
        if not code:
            continue
        normalized.append(
            {
                "code": code,
                "description": str(d.get("description") or ""),
                "severity": _severity(d.get("severity")),
                "status": _status(d),
                "affectedPartUids": (
                    list(d.get("affectedPartUids"))
                    if isinstance(d.get("affectedPartUids"), list)
                    else list(d.get("affected_part_uids"))
                    if isinstance(d.get("affected_part_uids"), list)
                    else []
                ),
            }
        )
    return normalized


# ── DTC → disassembly_sequences.json key mapping ─────────────────────────────
# Must match the keys in client/public/assets/vehicles/<id>/disassembly_sequences.json.
_DTC_TO_SEQUENCE: dict[str, str] = {
    # Ignition misfire + coil primary circuit faults → cylinder-specific spark plug sequences
    "P0301": "spark_plug_cyl1",
    "P0351": "spark_plug_cyl1",
    "P0302": "spark_plug_cyl2",
    "P0352": "spark_plug_cyl2",
    "P0303": "spark_plug_cyl3",
    "P0353": "spark_plug_cyl3",
    "P0304": "spark_plug_cyl4",
    "P0354": "spark_plug_cyl4",
    # MAF / fuel-trim / lean codes → air filter replacement
    "P0101": "air_filter_replacement",
    "P0171": "air_filter_replacement",
    "P0174": "air_filter_replacement",
}


def _dtc_to_sequence_id(dtc_codes: list[Any]) -> str | None:
    """Return the first matching sequence ID for the given DTC list, or None."""
    for entry in dtc_codes or []:
        code = str(entry.get("code") if isinstance(entry, dict) else entry).strip().upper()
        seq = _DTC_TO_SEQUENCE.get(code)
        if seq:
            return seq
    return None


def _resolve_sequence_id(session: dict[str, Any], state: DiagnosticState) -> str | None:
    if _runtime_troubleshoot_enabled():
        # Runtime troubleshoot carries per-step motion payloads, so a static
        # sequence_id is optional and usually omitted.
        session["workflow_sequence_id"] = None
        return None

    existing = session.get("workflow_sequence_id")
    if isinstance(existing, str) and existing.strip():
        return existing

    dtc_codes = state.get("dtc_codes") or []
    sequence_id = _dtc_to_sequence_id(dtc_codes) or f"wf-{uuid.uuid4().hex[:12]}"
    if sequence_id.startswith("wf-"):
        logger.warning(
            "_resolve_sequence_id: no sequence mapping for DTCs %s — "
            "3D explosion may not play",
            [str(d.get("code") if isinstance(d, dict) else d) for d in dtc_codes],
        )
    session["workflow_sequence_id"] = sequence_id
    return sequence_id


def _resolve_workflow_diagnosis_id(state: DiagnosticState) -> str:
    diagnosis_id = str(state.get("active_repair_diagnosis_id") or "").strip()
    if diagnosis_id:
        return diagnosis_id

    diagnoses = state.get("diagnoses") or []
    if not isinstance(diagnoses, list) or not diagnoses:
        return ""

    primary = diagnoses[0]
    if not isinstance(primary, dict):
        return ""

    diagnosis_id = str(primary.get("id") or "").strip()
    if diagnosis_id:
        state["active_repair_diagnosis_id"] = diagnosis_id
    return diagnosis_id


async def _publish_workflow_start(
    *,
    session: dict[str, Any],
    session_id: str,
    state: DiagnosticState,
    bus: EventBus,
) -> tuple[int, str | None] | None:
    steps = state.get("repair_steps") or []
    if not isinstance(steps, list) or not steps:
        return None

    sequence_id = _resolve_sequence_id(session, state)
    session["_workflow_steps_fp"] = json.dumps(steps, sort_keys=True, default=str)
    diagnosis_id = _resolve_workflow_diagnosis_id(state)
    active_step = next(
        (
            int(step.get("index") or 0)
            for step in steps
            if not step.get("blocked") and step.get("outcome") in (None, "")
        ),
        int((steps[0] or {}).get("index") or 1),
    )
    await bus.publish(
        "workflow.start",
        {
            "session_id": session_id,
            "steps": steps,
            "sequence_id": sequence_id,
            "diagnosis_id": diagnosis_id,
            "active_step": active_step,
        },
    )
    if diagnosis_id:
        await bus.publish(
            "bridge.command",
            {
                "method": "diagnosis_status_updated",
                "params": {"diagnosis_id": diagnosis_id, "status": "in_repair"},
            },
        )
    return len(steps), sequence_id


async def _maybe_publish_workflow_start(
    *,
    session: dict[str, Any],
    session_id: str,
    state: DiagnosticState,
    bus: EventBus,
) -> None:
    steps = state.get("repair_steps") or []
    if not isinstance(steps, list) or not steps:
        return

    # Only emit when the workflow step list changes.
    steps_fingerprint = json.dumps(steps, sort_keys=True, default=str)
    if session.get("_workflow_steps_fp") == steps_fingerprint:
        return

    await _publish_workflow_start(
        session=session,
        session_id=session_id,
        state=state,
        bus=bus,
    )


async def _invoke_engine(
    state: DiagnosticState, session_id: str
) -> tuple[DiagnosticState, str | None]:
    assert _engine is not None
    from backend.core.engine import engine_config

    try:
        logger.info(
            "engine.invoke session=%s dtcs=%d diagnoses=%d next=%s",
            session_id,
            len(state.get("dtc_codes") or []),
            len(state.get("diagnoses") or []),
            state.get("next_agent") or "-",
        )
        result = await _engine.ainvoke(state, config=engine_config(session_id))
        logger.info(
            "engine.return session=%s diagnoses=%d repair_steps=%d next=%s",
            session_id,
            len(result.get("diagnoses") or []),
            len(result.get("repair_steps") or []),
            result.get("next_agent") or "-",
        )
        return result, None
    except GraphRecursionError as exc:
        logger.warning("engine recursion limit hit for session %s: %s", session_id, exc)
        state["next_agent"] = "END"  # type: ignore[typeddict-item]
        state.setdefault("audit_log", []).append(
            {
                "timestamp": time.time(),
                "agent": "engine",
                "action": "recursion_limit_hit",
                "inputs": {"session_id": session_id},
                "outputs": {"error": str(exc)},
            }
        )
        return state, f"max iterations reached: {exc}"
    except Exception as exc:  # noqa: BLE001
        logger.exception("engine crashed for session %s", session_id)
        return state, f"engine error: {type(exc).__name__}: {exc}"


# ── Handlers ──────────────────────────────────────────────────────────────────

async def handle_user_message(params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    text = params.get("text", "")
    await bus.publish("chat.user_message", {"text": text, "params": params})

    if _engine is None:
        return {"status": "ok", "method": "user_message", "received_chars": len(text)}

    session_id = params.get("session_id", "default")
    turn_id = f"turn-{uuid.uuid4().hex[:8]}"
    logger.info(
        "bridge.user_message.start turn=%s session=%s text_len=%d selected_part=%s",
        turn_id,
        session_id,
        len(text or ""),
        params.get("selected_part_uid") or "-",
    )
    session = get_session(session_id)
    state = _diagnostic_state(session_id)

    user_msg: dict[str, Any] = {"role": "user", "content": text}
    if params.get("selected_part_uid"):
        user_msg["selected_part_uid"] = params["selected_part_uid"]
        state["selected_part_uid"] = params["selected_part_uid"]
    state.setdefault("messages", []).append(user_msg)

    state, engine_error = await _invoke_engine(state, session_id)
    await _maybe_write_traces(session_id, state)
    get_session(session_id)["diagnostic_state"] = state

    commands = _drain_pending_commands(state)
    ai_response = _build_ai_response(state)

    for cmd in commands:
        await bus.publish("bridge.command", cmd)
    await bus.publish("chat.ai_response", ai_response)
    await _maybe_publish_workflow_start(
        session=session, session_id=session_id, state=state, bus=bus
    )
    logger.info(
        "bridge.user_message.end turn=%s session=%s diagnoses=%d commands=%d next=%s engine_error=%s",
        turn_id,
        session_id,
        len(state.get("diagnoses") or []),
        len(commands),
        state.get("next_agent") or "-",
        engine_error or "none",
    )

    return {
        "status": "ok",
        "method": "user_message",
        "received_chars": len(text),
        "session_id": session_id,
        "ai_response": ai_response,
        "commands": commands,
        "engine_error": engine_error,
    }


async def handle_scan_request(params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    scan_type = params.get("scan_type", "quick")
    session_id = params.get("session_id", "default")
    turn_id = f"turn-{uuid.uuid4().hex[:8]}"
    logger.info(
        "bridge.scan_request.start turn=%s session=%s scan_type=%s",
        turn_id,
        session_id,
        scan_type,
    )
    session = get_session(session_id)

    await bus.publish(
        "scan.progress",
        {"session_id": session_id, "status": "Connecting..."},
    )

    if _obd_error is not None:
        await bus.publish(
            "scan.error",
            {"session_id": session_id, "error": _obd_error},
        )
        return {
            "status": "error",
            "method": "scan_request",
            "scan_type": scan_type,
            "session_id": session_id,
            "error": _obd_error,
        }

    result: dict[str, Any] = {
        "status": "ok",
        "method": "scan_request",
        "scan_type": scan_type,
        "session_id": session_id,
    }

    if _vin_reader is not None:
        await bus.publish(
            "scan.progress",
            {"session_id": session_id, "status": "Reading VIN..."},
        )
        vin = await _read_vin_safely()
        if vin:
            try:
                profile: VehicleProfile = resolve_vehicle_model(vin)
            except Exception as exc:  # noqa: BLE001
                logger.warning("scan_request: vehicle resolve failed for %s: %s", vin, exc)
            else:
                payload = profile.to_client_payload()
                session["vehicle"] = payload
                session["vin"] = vin
                session["vehicle_profile_id"] = profile.id
                _stream_thresholds_for_session(session)
                await bus.publish("vehicle.resolved", payload)
                result["vehicle"] = payload
                result["set_vehicle"] = {"vehicle_id": profile.id, "vin": vin}

    await bus.publish("scan.requested", {"scan_type": scan_type, "session_id": session_id})

    # Always attempt safe reads so scan_request is useful even when the engine
    # is not installed (fail-soft dev mode).
    await bus.publish(
        "scan.progress",
        {"session_id": session_id, "status": "Reading DTCs..."},
    )
    dtcs = await _read_dtcs_safely()
    normalized_dtcs = _normalize_dtcs(dtcs or [])
    for dtc in normalized_dtcs:
        await bus.publish("scan.dtc_detected", dtc)

    await bus.publish(
        "scan.progress",
        {"session_id": session_id, "status": "Scanning ECUs..."},
    )
    pids = await _read_pids_safely()
    result["dtcs"] = normalized_dtcs
    result["pids"] = pids or []
    logger.info(
        "scan_request: session=%s vin=%s dtcs=%d pids=%d engine=%s",
        session_id,
        "set" if session.get("vin") else "unset",
        len(result["dtcs"]),
        len(result["pids"]),
        "on" if _engine is not None else "off",
    )
    await bus.publish(
        "scan.complete",
        {
            "session_id": session_id,
            "scan_type": scan_type,
            "dtcs": result["dtcs"],
            "pids": result["pids"],
            "vehicle": result.get("vehicle"),
        },
    )
    logger.info(
        "bridge.scan_request.reads turn=%s session=%s dtcs=%d pids=%d",
        turn_id,
        session_id,
        len(result["dtcs"]),
        len(result["pids"]),
    )

    if _engine is None:
        logger.info(
            "bridge.scan_request.end turn=%s session=%s engine=off",
            turn_id,
            session_id,
        )
        return result

    await bus.publish(
        "scan.progress",
        {"session_id": session_id, "status": "Analyzing..."},
    )

    session = get_session(session_id)
    state = _diagnostic_state(session_id)
    state["dtc_codes"] = list(dtcs or [])
    state["sensor_readings"] = list(pids or [])
    state["diagnoses"] = []
    state["repair_steps"] = []
    state["selected_part_uid"] = None
    state["active_repair_diagnosis_id"] = None
    state["pending_commands"] = []
    state["diagnosis_traces"] = {}

    synthetic = f"Scan request received ({scan_type}). Route through scan node."
    state.setdefault("messages", []).append({"role": "user", "content": synthetic})
    state["next_agent"] = "scan"  # type: ignore[typeddict-item]

    state, engine_error = await _invoke_engine(state, session_id)
    await _maybe_write_traces(session_id, state)
    session["diagnostic_state"] = state

    commands = _drain_pending_commands(state)
    ai_response = _build_ai_response(state)

    for cmd in commands:
        await bus.publish("bridge.command", cmd)
    await bus.publish("chat.ai_response", ai_response)
    await _maybe_publish_workflow_start(
        session=session, session_id=session_id, state=state, bus=bus
    )
    logger.info(
        "bridge.scan_request.end turn=%s session=%s diagnoses=%d commands=%d next=%s engine_error=%s",
        turn_id,
        session_id,
        len(state.get("diagnoses") or []),
        len(commands),
        state.get("next_agent") or "-",
        engine_error or "none",
    )

    result["synthetic_prompt"] = synthetic
    result["ai_response"] = ai_response
    result["commands"] = commands
    result["engine_error"] = engine_error
    return result


async def handle_confirmation_response(
    params: dict[str, Any], bus: EventBus
) -> dict[str, Any]:
    request_id = params.get("request_id", "")
    confirmed = bool(params.get("confirmed", False))
    selected = params.get("selected_alternative")
    await bus.publish(
        "confirmation.response",
        {"request_id": request_id, "confirmed": confirmed, "selected": selected},
    )
    return {
        "status": "ok",
        "method": "confirmation_response",
        "request_id": request_id,
        "confirmed": confirmed,
    }


async def handle_start_repair_workflow(
    params: dict[str, Any], bus: EventBus
) -> dict[str, Any]:
    diagnosis_id = str(params.get("diagnosis_id") or "")
    session_id = str(params.get("session_id") or "default")
    requested_root_part = str(params.get("root_cause_part_uid") or "").strip() or None

    session = get_session(session_id)
    state = _diagnostic_state(session_id)
    diagnoses = state.get("diagnoses") or []
    selected_diag: dict[str, Any] | None = None

    if diagnosis_id:
        for d in diagnoses:
            if str(d.get("id") or "") == diagnosis_id:
                selected_diag = d
                break
        if selected_diag is None:
            return {
                "status": "ok",
                "method": "start_repair_workflow",
                "diagnosis_id": diagnosis_id,
                "started": False,
                "reused_existing": False,
                "step_count": 0,
                "sequence_id": session.get("workflow_sequence_id"),
                "error": {
                    "code": "invalid_params",
                    "message": f"unknown diagnosis_id: {diagnosis_id}",
                },
            }
    elif diagnoses:
        selected_diag = diagnoses[0]
        diagnosis_id = str(selected_diag.get("id") or "")

    # Ensure troubleshoot runs against the clicked diagnosis.
    if selected_diag is not None and diagnoses:
        reordered = [selected_diag, *[d for d in diagnoses if d is not selected_diag]]
        state["diagnoses"] = reordered

    selected_part_uid = requested_root_part
    if not selected_part_uid and selected_diag is not None:
        selected_part_uid = (
            str(selected_diag.get("root_cause_part_uid") or "").strip() or None
        )
        if not selected_part_uid:
            affected = selected_diag.get("affected_part_uids") or []
            if isinstance(affected, list) and affected:
                selected_part_uid = str(affected[0]).strip() or None
    if selected_part_uid:
        state["selected_part_uid"] = selected_part_uid

    existing_steps = state.get("repair_steps") or []
    active_diag = state.get("active_repair_diagnosis_id")

    if isinstance(existing_steps, list) and existing_steps and active_diag == diagnosis_id:
        # Same diagnosis — safe to reuse cached steps.
        published = await _publish_workflow_start(
            session=session,
            session_id=session_id,
            state=state,
            bus=bus,
        )
        step_count, sequence_id = published if published else (0, None)
        return {
            "status": "ok",
            "method": "start_repair_workflow",
            "diagnosis_id": diagnosis_id,
            "started": True,
            "reused_existing": True,
            "step_count": step_count,
            "sequence_id": sequence_id,
        }

    # Different diagnosis (or no existing steps) — clear stale repair state before generating.
    if isinstance(existing_steps, list) and existing_steps:
        state["repair_steps"] = []
        state["active_repair_diagnosis_id"] = None
        session["diagnostic_state"] = state

    if _engine is None:
        return {
            "status": "ok",
            "method": "start_repair_workflow",
            "diagnosis_id": diagnosis_id,
            "started": False,
            "reused_existing": False,
            "step_count": 0,
            "sequence_id": None,
            "error": {"code": "engine_unavailable", "message": "diagnostic engine not configured"},
        }

    state["next_agent"] = "troubleshoot"  # type: ignore[typeddict-item]
    state, engine_error = await _invoke_engine(state, session_id)
    state["active_repair_diagnosis_id"] = diagnosis_id
    await _maybe_write_traces(session_id, state)
    session["diagnostic_state"] = state

    commands = _drain_pending_commands(state)
    ai_response = _build_ai_response(state)
    for cmd in commands:
        await bus.publish("bridge.command", cmd)
    await bus.publish("chat.ai_response", ai_response)
    published = await _publish_workflow_start(
        session=session,
        session_id=session_id,
        state=state,
        bus=bus,
    )

    step_count, sequence_id = published if published else (0, None)
    return {
        "status": "ok",
        "method": "start_repair_workflow",
        "diagnosis_id": diagnosis_id,
        "started": bool(step_count > 0),
        "reused_existing": False,
        "step_count": step_count,
        "sequence_id": sequence_id,
        "engine_error": engine_error,
    }


async def handle_step_outcome(
    params: dict[str, Any], bus: EventBus
) -> dict[str, Any]:
    from backend.agents.troubleshoot_agent import TroubleshootAgent

    session_id = str(params.get("session_id") or "default")
    step_index = int(params.get("step_index") or 0)
    outcome = str(params.get("outcome") or "").strip().lower()
    details = (
        params.get("details")
        if isinstance(params.get("details"), str)
        else params.get("reason")
    )
    details_str = str(details).strip() if details else None
    session = get_session(session_id)
    state = _diagnostic_state(session_id)

    TroubleshootAgent.record_step_outcome(
        state=state,
        step_index=step_index,
        outcome=outcome,
        details=details_str,
    )

    steps = state.get("repair_steps") or []
    next_index = step_index + 1
    has_next = next_index <= len(steps)
    ai_response: dict[str, Any] | None = None
    replan_result: dict[str, Any] | None = None

    if outcome in {"pass", "skip"} and has_next:
        next_step = next((s for s in steps if int(s.get("index", 0)) == next_index), None)
        if next_step:
            TroubleshootAgent.queue_step_commands(state, next_step)
            ai_response = {
                "text": f"Proceeding to step {next_index}: {next_step.get('instruction', '')}",
                "confidence": 0.9,
                "diagnoses": [],
                "citations": [],
            }
    elif outcome == "fail":
        agent = _repair_replan_agent or TroubleshootAgent()
        replan_result = await agent.replan_after_step_failure(
            state,
            step_index=step_index,
            details=details_str,
        )
        steps = state.get("repair_steps") or []
        ai_response = {
            "text": replan_result.get("message")
            or "Let me reassess based on that issue before continuing.",
            "confidence": 0.78 if replan_result.get("status") == "updated_workflow" else 0.55,
            "diagnoses": [],
            "citations": [],
        }

    session["diagnostic_state"] = state
    commands = _drain_pending_commands(state)
    for cmd in commands:
        await bus.publish("bridge.command", cmd)
    if ai_response:
        await bus.publish("chat.ai_response", ai_response)
    if replan_result and replan_result.get("status") == "updated_workflow":
        await _publish_workflow_start(
            session=session,
            session_id=session_id,
            state=state,
            bus=bus,
        )

    response = {
        "status": "ok",
        "method": "step_outcome",
        "session_id": session_id,
        "step_index": step_index,
        "outcome": outcome,
        "has_next_step": has_next,
        "commands": commands,
        "ai_response": ai_response,
    }
    if replan_result is not None:
        response.update(
            {
                "replanned": replan_result.get("status") == "updated_workflow",
                "replan_status": replan_result.get("status"),
                "issue_type": replan_result.get("issue_type"),
                "step_count": replan_result.get("step_count", len(steps)),
            }
        )
    return response


async def handle_part_selected(params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    part_uid = params.get("part_uid", "")
    await bus.publish("twin.part_selected", {"part_uid": part_uid})
    return {"status": "ok", "method": "part_selected", "part_uid": part_uid}


async def handle_feedback(params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    diagnosis_id = str(params.get("diagnosis_id") or "")
    rating = int(params.get("rating") or 0)
    session_id = str(params.get("session_id") or "default")
    correction: dict[str, Any] | None = params.get("correction")  # type: ignore[assignment]

    await bus.publish("feedback.received", {"diagnosis_id": diagnosis_id, "rating": rating})

    if _kg_bypass_enabled() or _age_client is None:
        return {"status": "ok", "method": "feedback", "diagnosis_id": diagnosis_id}

    from backend.knowledge_graph.decision_trace import update_outcome

    state = _diagnostic_state(session_id)
    traces: dict[str, Any] = state.get("diagnosis_traces") or {}  # type: ignore[assignment]
    meta: dict[str, Any] | None = traces.get(diagnosis_id)

    weight_update: dict[str, Any] = {}

    if meta:
        trace_id: str = meta["trace_id"]
        primary_dtc: str | None = meta.get("primary_dtc")
        part_uid: str | None = meta.get("root_cause_part_uid")

        try:
            if correction:
                wrong = str(correction.get("wrong_part_uid") or part_uid or "")
                correct = str(correction.get("correct_part_uid") or "")
                reason = str(correction.get("reason") or "")
                if wrong and correct and primary_dtc:
                    wrong_w, correct_w = await _bayesian_updater.update_on_correction(
                        primary_dtc, wrong, correct, trace_id
                    )
                    weight_update = {
                        "dtc_code": primary_dtc,
                        "wrong_part_uid": wrong,
                        "wrong_weight": round(wrong_w, 4),
                        "correct_part_uid": correct,
                        "correct_weight": round(correct_w, 4),
                    }
                await update_outcome(
                    _age_client, trace_id, "denied", rating / 5.0,
                    failure_reason=reason,
                )
            elif rating >= 4:
                if primary_dtc and part_uid:
                    edge = await _bayesian_updater._fetch_edge(primary_dtc, part_uid)
                    old_w = round(edge[0], 4) if edge else None
                    new_w = await _bayesian_updater.update_on_confirmation(
                        primary_dtc, part_uid, trace_id
                    )
                    weight_update = {
                        "dtc_code": primary_dtc,
                        "part_uid": part_uid,
                        "old_weight": old_w,
                        "new_weight": round(new_w, 4),
                    }
                await update_outcome(_age_client, trace_id, "confirmed", rating / 5.0)
            else:
                if primary_dtc and part_uid:
                    new_w = await _bayesian_updater.update_on_denial(
                        primary_dtc, part_uid, trace_id
                    )
                    weight_update = {
                        "dtc_code": primary_dtc,
                        "part_uid": part_uid,
                        "new_weight": round(new_w, 4),
                    }
                await update_outcome(_age_client, trace_id, "partial", rating / 5.0)
            get_ace_scheduler().record_outcome()
        except Exception as exc:  # noqa: BLE001 — fail-soft
            logger.warning("handle_feedback: KG update failed for %s: %s", diagnosis_id, exc)

    return {
        "status": "ok",
        "method": "feedback",
        "diagnosis_id": diagnosis_id,
        "weight_update": weight_update,
    }


async def handle_repair_completed(
    params: dict[str, Any], bus: EventBus
) -> dict[str, Any]:
    """Record holistic repair-session outcome and close the episodic trace.

    Called once by the frontend when all workflow steps are finished.  Updates
    the AGE episodic trace with the overall outcome score so the Bayesian KG
    has a session-level signal in addition to the per-step ``step_outcome``
    messages.

    Args:
        params: JSON-RPC params containing ``session_id``, ``diagnosis_id``,
            ``outcome`` (``"success"`` | ``"partial"`` | ``"failed"``), and
            ``step_outcomes`` (list of ``{index, outcome}`` dicts).
        bus: The session event bus.

    Returns:
        Acknowledgement dict with ``status``, ``diagnosis_id``, and
        ``outcome``.
    """
    session_id = str(params.get("session_id") or "default")
    diagnosis_id = str(params.get("diagnosis_id") or "")
    outcome = str(params.get("outcome") or "success")

    _SCORE_MAP: dict[str, float] = {"success": 1.0, "partial": 0.5, "failed": 0.0}
    score = _SCORE_MAP.get(outcome, 0.5)

    await bus.publish("repair.completed", {"diagnosis_id": diagnosis_id, "outcome": outcome})

    # Clear per-diagnosis repair state so the next repair request starts fresh.
    state = _diagnostic_state(session_id)
    if state.get("active_repair_diagnosis_id") == diagnosis_id:
        state["repair_steps"] = []
        state["active_repair_diagnosis_id"] = None
        get_session(session_id)["diagnostic_state"] = state

    # Push resolved/rejected status to the client immediately.
    client_status = "resolved" if outcome in ("success", "partial") else "rejected"
    await bus.publish(
        "bridge.command",
        {
            "method": "diagnosis_status_updated",
            "params": {"diagnosis_id": diagnosis_id, "status": client_status},
        },
    )

    if not _kg_bypass_enabled() and _age_client is not None:
        from backend.knowledge_graph.decision_trace import (  # noqa: PLC0415
            canonicalize_outcome_status,
            update_outcome,
        )

        traces: dict[str, Any] = state.get("diagnosis_traces") or {}
        meta: dict[str, Any] | None = traces.get(diagnosis_id)
        if meta:
            try:
                canonical_outcome = canonicalize_outcome_status(outcome)
                await update_outcome(_age_client, meta["trace_id"], canonical_outcome, score)
                get_ace_scheduler().record_outcome()
            except Exception as exc:  # noqa: BLE001 — fail-soft
                logger.warning(
                    "handle_repair_completed: trace update failed for %s: %s",
                    diagnosis_id, exc,
                )

    return {"status": "ok", "diagnosis_id": diagnosis_id, "outcome": outcome}


async def handle_list_pending_reviews(
    params: dict[str, Any], bus: Any
) -> dict[str, Any]:
    """Return all curator_approved PendingProposal nodes awaiting human decision.

    Returns:
        {"result": {"count": int, "proposals": list[dict]}}
    """
    if _age_client is None:
        return {"result": {"count": 0, "proposals": []}}

    rows = await _age_client.execute_cypher(
        graph="autodiag_procedural",
        query="""
            MATCH (p:PendingProposal {status: 'curator_approved'})
            RETURN p.id                    AS id,
                   p.dtc_pattern           AS dtc_pattern,
                   p.vehicle_class         AS vehicle_class,
                   p.evidence_count        AS evidence_count,
                   p.confirmation_rate     AS confirmation_rate,
                   p.denial_rate           AS denial_rate,
                   p.proposed_change       AS proposed_change,
                   p.supporting_trace_ids  AS supporting_trace_ids,
                   p.curator_reason        AS curator_reason,
                   p.created_at            AS created_at
            ORDER BY p.created_at DESC
        """,
        columns=[
            "id", "dtc_pattern", "vehicle_class", "evidence_count",
            "confirmation_rate", "denial_rate", "proposed_change",
            "supporting_trace_ids", "curator_reason", "created_at",
        ],
    )

    import json as _json  # noqa: PLC0415
    proposals = [
        {**row, "supporting_trace_ids": _json.loads(row.get("supporting_trace_ids") or "[]")}
        for row in rows
    ]
    return {"result": {"count": len(proposals), "proposals": proposals}}


async def handle_submit_skill_review(
    params: dict[str, Any], bus: Any
) -> dict[str, Any]:
    """Record a technician approve/deny decision on a curator_approved proposal.

    Expected params:
        proposal_id (str): The PendingProposal to review.
        decision (str): 'approve' or 'deny'.
        technician_id (str, optional): Audit identifier.
        notes (str, optional): Free-text technician comment.

    Returns:
        {"result": {"status": "approved"|"denied", "proposal_id": str}}
        or {"error": {"code": -32602, "message": str}} on invalid input.
    """
    proposal_id = params.get("proposal_id")
    decision = params.get("decision")

    if not proposal_id:
        return {"error": {"code": INVALID_PARAMS, "message": "proposal_id is required"}}
    if decision not in ("approve", "deny"):
        return {"error": {"code": INVALID_PARAMS, "message": "decision must be 'approve' or 'deny'"}}

    if _age_client is None:
        return {"error": {"code": INTERNAL_ERROR, "message": "Knowledge graph unavailable"}}

    new_status = "human_approved" if decision == "approve" else "human_denied"

    rows = await _age_client.execute_cypher(
        graph="autodiag_procedural",
        query="""
            MATCH (p:PendingProposal {id: $id, status: 'curator_approved'})
            SET p.status           = $status,
                p.technician_id    = $technician_id,
                p.technician_notes = $notes,
                p.reviewed_at      = $ts
            RETURN p.id AS id
        """,
        params={
            "id":            proposal_id,
            "status":        new_status,
            "technician_id": params.get("technician_id") or "",
            "notes":         params.get("notes") or "",
            "ts":            time.time(),
        },
        columns=["id"],
    )

    if not rows:
        return {
            "error": {
                "code": INVALID_PARAMS,
                "message": f"Proposal {proposal_id} not found or not in curator_approved status",
            }
        }

    logger.info(
        "Human review: %s proposal=%s technician=%s",
        new_status, proposal_id, params.get("technician_id", "unknown"),
    )
    status_label = "approved" if decision == "approve" else "denied"
    return {"result": {"status": status_label, "proposal_id": proposal_id}}


async def handle_promote_skill_version(
    params: dict[str, Any], bus: Any
) -> dict[str, Any]:
    """Promote a human_approved PendingProposal to a new SkillVersion.

    Expected params:
        proposal_id (str): ID of the human_approved PendingProposal.

    Returns:
        {"result": {"new_version": str, "skill_name": str,
                    "success_rate": float, "new_version_id": str}}
        or {"error": {"code": int, "message": str}} on failure.
    """
    proposal_id = params.get("proposal_id")
    if not proposal_id:
        return {"error": {"code": INVALID_PARAMS, "message": "proposal_id is required"}}
    if _age_client is None:
        return {"error": {"code": INTERNAL_ERROR, "message": "Knowledge graph unavailable"}}

    from backend.knowledge_graph.skill_version_manager import promote_proposal
    result = await promote_proposal(_age_client, proposal_id)

    if "error" in result:
        return {"error": {"code": INTERNAL_ERROR, "message": result["error"]}}
    return {"result": result}


async def dispatch(method: str, params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    match method:
        case "user_message":
            return await handle_user_message(params, bus)
        case "scan_request":
            return await handle_scan_request(params, bus)
        case "part_selected":
            return await handle_part_selected(params, bus)
        case "feedback":
            return await handle_feedback(params, bus)
        case "confirmation_response":
            return await handle_confirmation_response(params, bus)
        case "start_repair_workflow":
            return await handle_start_repair_workflow(params, bus)
        case "step_outcome":
            return await handle_step_outcome(params, bus)
        case "repair_completed":
            return await handle_repair_completed(params, bus)
        case "list_pending_reviews":
            return await handle_list_pending_reviews(params, bus)
        case "submit_skill_review":
            return await handle_submit_skill_review(params, bus)
        case "promote_skill_version":
            return await handle_promote_skill_version(params, bus)
        case _:
            raise KeyError(method)


async def handle_message(raw_text: str, bus: EventBus) -> dict[str, Any]:
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return _error(None, PARSE_ERROR, f"invalid JSON: {exc.msg}")

    ok, err = validate_request(parsed)
    if not ok:
        assert err is not None
        return err

    method = parsed["method"]
    req_id = parsed["id"]
    params = parsed.get("params", {}) or {}

    if method not in KNOWN_METHODS:
        return _error(
            req_id,
            METHOD_NOT_FOUND,
            f"method '{method}' not found",
            data={"known": sorted(KNOWN_METHODS)},
        )

    try:
        result = await dispatch(method, params, bus)
    except Exception as exc:  # noqa: BLE001
        logger.exception("bridge: handler for %s failed", method)
        return _error(req_id, INTERNAL_ERROR, str(exc))

    return _result(req_id, result)


# ── WebSocket endpoint ────────────────────────────────────────────────────────

async def websocket_endpoint(ws: WebSocket) -> None:
    """Accept the connection and serve JSON-RPC requests until disconnect.

    Three concurrent tasks run for every connected client:

    1. **Drain loop** — serialises all outgoing writes to the socket.
    2. **Sensor push loop** — every 500 ms pushes ``update_sensors``.
    3. **Receiver loop** (this coroutine) — reads incoming frames and
       enqueues response dicts.

    An ``asyncio.Queue`` acts as the single write channel so Starlette's
    non-concurrent WebSocket send is never called from two coroutines
    simultaneously.
    """
    await ws.accept()
    bus = get_event_bus()
    client = f"{ws.client.host}:{ws.client.port}" if ws.client else "unknown"
    logger.info("bridge: client connected (%s)", client)

    # None is the sentinel that stops the drain loop
    send_q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    session_id_ref = {
        "session_id": str(ws.query_params.get("session_id") or "default")
    }

    async def _on_ai_response(_subject: str, payload: dict[str, Any]) -> None:
        await send_q.put({"jsonrpc": "2.0", "method": "ai_response", "params": payload})

    async def _on_bridge_command(_subject: str, payload: dict[str, Any]) -> None:
        method = str(payload.get("method") or "")
        params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
        if not method:
            return
        await send_q.put({"jsonrpc": "2.0", "method": method, "params": params})

    async def _on_scan_complete(_subject: str, payload: dict[str, Any]) -> None:
        await send_q.put({"jsonrpc": "2.0", "method": "scan_complete", "params": payload})

    async def _on_scan_progress(_subject: str, payload: dict[str, Any]) -> None:
        await send_q.put({"jsonrpc": "2.0", "method": "scan_progress", "params": payload})

    async def _on_dtc_detected(_subject: str, payload: dict[str, Any]) -> None:
        await send_q.put({"jsonrpc": "2.0", "method": "dtc_detected", "params": payload})

    async def _on_workflow_start(_subject: str, payload: dict[str, Any]) -> None:
        await send_q.put({"jsonrpc": "2.0", "method": "start_workflow", "params": payload})

    await bus.subscribe("chat.ai_response", _on_ai_response)
    await bus.subscribe("bridge.command", _on_bridge_command)
    await bus.subscribe("scan.complete", _on_scan_complete)
    await bus.subscribe("scan.progress", _on_scan_progress)
    await bus.subscribe("scan.dtc_detected", _on_dtc_detected)
    await bus.subscribe("workflow.start", _on_workflow_start)

    async def _drain() -> None:
        """Pop from send_q and write to the socket; stops on None sentinel."""
        while True:
            msg = await send_q.get()
            if msg is None:
                return
            try:
                await ws.send_json(msg)
            except Exception:  # noqa: BLE001
                return

    drain_task = asyncio.create_task(_drain())
    sensor_task = asyncio.create_task(_sensor_stream_loop(send_q, session_id_ref))

    try:
        while True:
            raw = await ws.receive_text()
            try:
                frame = json.loads(raw)
                params = frame.get("params") if isinstance(frame, dict) else None
                if isinstance(params, dict) and params.get("session_id"):
                    session_id_ref["session_id"] = str(params["session_id"])
            except Exception:  # noqa: BLE001
                pass
            response = await handle_message(raw, bus)
            await send_q.put(response)
    except WebSocketDisconnect:
        logger.info("bridge: client disconnected (%s)", client)
    except Exception:  # noqa: BLE001
        logger.exception("bridge: unexpected error for %s", client)
        try:
            await ws.close(code=1011)
        except RuntimeError:
            pass
    finally:
        try:
            await bus.unsubscribe("chat.ai_response", _on_ai_response)
            await bus.unsubscribe("bridge.command", _on_bridge_command)
            await bus.unsubscribe("scan.complete", _on_scan_complete)
            await bus.unsubscribe("scan.progress", _on_scan_progress)
            await bus.unsubscribe("scan.dtc_detected", _on_dtc_detected)
            await bus.unsubscribe("workflow.start", _on_workflow_start)
        except Exception:  # noqa: BLE001
            pass
        sensor_task.cancel()
        try:
            await sensor_task
        except asyncio.CancelledError:
            pass
        # Stop the drain loop and wait for it to flush the queue
        await send_q.put(None)
        try:
            await asyncio.wait_for(drain_task, timeout=2.0)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            drain_task.cancel()


# ── VIN / DTC / PID readers ───────────────────────────────────────────────────

async def _read_vin_safely() -> str:
    if _vin_reader is None:
        return ""
    try:
        outcome = _vin_reader()
        if hasattr(outcome, "__await__"):
            outcome = await outcome  # type: ignore[assignment]
        return str(outcome or "")
    except Exception as exc:  # noqa: BLE001
        logger.warning("scan_request: VIN reader raised: %s", exc)
        return ""


async def _read_dtcs_safely() -> list[dict[str, Any]]:
    if _dtc_reader is None:
        return []
    try:
        outcome = _dtc_reader()
        if hasattr(outcome, "__await__"):
            outcome = await outcome  # type: ignore[assignment]
        return list(outcome or [])
    except Exception as exc:  # noqa: BLE001
        logger.warning("scan_request: DTC reader raised: %s", exc)
        return []


async def _read_pids_safely() -> list[dict[str, Any]]:
    if _pid_reader is None:
        return []
    try:
        outcome = _pid_reader()
        if hasattr(outcome, "__await__"):
            outcome = await outcome  # type: ignore[assignment]
        return list(outcome or [])
    except Exception as exc:  # noqa: BLE001
        logger.warning("scan_request: PID reader raised: %s", exc)
        return []
