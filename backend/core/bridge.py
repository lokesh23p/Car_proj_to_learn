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
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Awaitable, Callable, Optional, Union

from fastapi import WebSocket, WebSocketDisconnect

try:
    from langgraph.errors import GraphRecursionError
except ImportError:  # pragma: no cover — langgraph optional at import-time
    class GraphRecursionError(RuntimeError):  # type: ignore[no-redef]
        pass

from backend.core.event_bus import EventBus, get_event_bus
from backend.core.state import DiagnosticState, empty_state
from backend.services.vehicle_service import (
    VehicleProfile,
    resolve_vehicle_model,
)

logger = logging.getLogger(__name__)

# ── session + dependency injection hooks ────────────────────────
# In Phase 1 the bridge had no DB; sessions lived in this dict for the
# lifetime of the process. With the LangGraph engine attached, the
# *authoritative* state lives in the checkpointer (MemorySaver in Phase
# 3, PostgresSaver in Phase 5). ``SESSION_STORE`` is still used for the
# non-engine code paths and for caching a per-session
# :class:`DiagnosticState` snapshot the bridge can mutate freely.
SESSION_STORE: dict[str, dict[str, Any]] = {}

# A callable returning the current VIN. Set by ``set_vin_reader`` from
# ``main.py`` (which wires in the OBD MCP client) or by tests. ``None``
# means "no OBD adapter attached" — scan_request will skip the resolve
# step rather than fail.
VinReader = Callable[[], Union[str, Awaitable[str]]]
DtcReader = Callable[[], Union[list[dict[str, Any]], Awaitable[list[dict[str, Any]]]]]
PidReader = Callable[[], Union[list[dict[str, Any]], Awaitable[list[dict[str, Any]]]]]

_vin_reader: Optional[VinReader] = None
_dtc_reader: Optional[DtcReader] = None
_pid_reader: Optional[PidReader] = None
_engine: Any | None = None


def set_vin_reader(reader: Optional[VinReader]) -> None:
    """Install (or clear) the VIN-reading callback used by ``scan_request``.

    The reader may be sync or async. Pass ``None`` to detach.
    """
    global _vin_reader
    _vin_reader = reader


def set_dtc_reader(reader: Optional[DtcReader]) -> None:
    """Install (or clear) the DTC-reading callback used by ``scan_request``."""
    global _dtc_reader
    _dtc_reader = reader


def set_pid_reader(reader: Optional[PidReader]) -> None:
    """Install (or clear) the PID-reading callback used by ``scan_request``."""
    global _pid_reader
    _pid_reader = reader


def set_engine(engine: Any | None) -> None:
    """Install (or clear) the compiled LangGraph engine the bridge invokes.

    When ``None``, ``user_message`` / ``scan_request`` fall back to the
    Phase 1 stub handlers so legacy WS/validation tests stay green.
    """
    global _engine
    _engine = engine


def get_engine() -> Any | None:
    return _engine


def get_session(session_id: str) -> dict[str, Any]:
    """Return the mutable session dict for ``session_id``, creating it on first use."""
    return SESSION_STORE.setdefault(session_id, {})

# ── JSON-RPC 2.0 error codes ──────────────────────────────────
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
})


def _error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "error": err, "id": req_id}


def _result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "result": result, "id": req_id}


def validate_request(raw: Any) -> tuple[bool, dict[str, Any] | None]:
    """Validate a parsed JSON object against the JSON-RPC 2.0 request shape.

    Returns:
        ``(True, None)`` if valid, otherwise ``(False, error_response)`` where
        ``error_response`` is a JSON-RPC error object ready to send.
    """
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


# ── Engine-aware session state helpers ──────────────────────────

def _diagnostic_state(session_id: str) -> DiagnosticState:
    """Return (or create) the per-session DiagnosticState shadow copy."""
    session = get_session(session_id)
    state = session.get("diagnostic_state")
    if state is None:
        state = empty_state(session_id)
        # Surface any vehicle info that scan_request already cached.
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


def _drain_pending_commands(state: DiagnosticState) -> list[dict[str, Any]]:
    """Pop any 3D/bridge commands the agents queued on this turn."""
    commands = state.get("pending_commands") or []  # type: ignore[typeddict-item]
    # Clear so the next turn starts empty
    if commands:
        state["pending_commands"] = []  # type: ignore[typeddict-item]
    return list(commands)


def _last_assistant_message(state: DiagnosticState) -> dict[str, Any] | None:
    for msg in reversed(state.get("messages") or []):
        if isinstance(msg, dict) and msg.get("role") == "assistant":
            return msg
    return None


def _build_ai_response(state: DiagnosticState) -> dict[str, Any]:
    """Summarize the agent run into the JSON-RPC ``ai_response`` payload."""
    assistant = _last_assistant_message(state) or {}
    diagnoses = state.get("diagnoses") or []
    top = diagnoses[0] if diagnoses else None
    return {
        "text": assistant.get("content", ""),
        "confidence": float(top.get("confidence", 0.0)) if top else 0.0,
        "diagnoses": [
            {
                "id": d.get("id"),
                "cause": d.get("cause") or d.get("summary", ""),
                "confidence": d.get("confidence"),
                "affected_part_uids": d.get("affected_part_uids") or [],
                "severity": d.get("severity", "info"),
            }
            for d in diagnoses
        ],
        "citations": assistant.get("citations") or [],
        "repair_steps": state.get("repair_steps") or [],
        "next_agent": state.get("next_agent"),
    }


async def _invoke_engine(
    state: DiagnosticState, session_id: str
) -> tuple[DiagnosticState, str | None]:
    """Run the compiled engine with the shared recursion / thread config.

    Returns the updated state and an optional error string if the engine
    hit its recursion limit. The bridge never lets a graph error escape
    to the WS client.
    """
    assert _engine is not None
    from backend.core.engine import engine_config  # late import to avoid cycles

    try:
        result = await _engine.ainvoke(state, config=engine_config(session_id))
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


# ── Handlers ─────────────────────────────────────────────────────
# When no engine is installed, the handlers return the Phase 1 stub
# responses so existing WS tests stay green. When an engine is installed
# they drive the full LangGraph pipeline and return an enriched payload.

async def handle_user_message(params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    text = params.get("text", "")
    await bus.publish("chat.user_message", {"text": text, "params": params})

    if _engine is None:
        return {"status": "ok", "method": "user_message", "received_chars": len(text)}

    session_id = params.get("session_id", "default")
    state = _diagnostic_state(session_id)

    user_msg: dict[str, Any] = {"role": "user", "content": text}
    if params.get("selected_part_uid"):
        user_msg["selected_part_uid"] = params["selected_part_uid"]
        state["selected_part_uid"] = params["selected_part_uid"]
    state.setdefault("messages", []).append(user_msg)

    state, engine_error = await _invoke_engine(state, session_id)
    get_session(session_id)["diagnostic_state"] = state

    commands = _drain_pending_commands(state)
    ai_response = _build_ai_response(state)

    for cmd in commands:
        await bus.publish("bridge.command", cmd)
    await bus.publish("chat.ai_response", ai_response)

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
    """Begin a diagnostic scan: resolve the vehicle, then publish the request.

    The scan pipeline is the entry point for vehicle identification. We
    read the VIN from the OBD adapter (when one is attached), resolve it
    against the asset manifest, store the resulting :class:`VehicleProfile`
    in the session, and embed a ``set_vehicle`` payload in the response so
    the client can swap in the correct GLB and metadata.

    Missing VIN reader → vehicle resolution is skipped (the response still
    carries ``status: ok`` and the scan event still publishes), so the
    bridge stays useful for offline tests and disconnected adapters.

    When a LangGraph engine is installed, the handler also reads DTCs and
    PIDs (via their registered readers), injects a synthetic user message
    summarising the scan, and runs the full diagnostic pipeline. The
    response then carries ``ai_response``, ``commands``, and the enriched
    engine payload alongside the legacy ``vehicle`` / ``set_vehicle``
    fields.
    """
    scan_type = params.get("scan_type", "quick")
    session_id = params.get("session_id", "default")
    session = get_session(session_id)

    result: dict[str, Any] = {
        "status": "ok",
        "method": "scan_request",
        "scan_type": scan_type,
        "session_id": session_id,
    }

    # ── vehicle identification ──────────────────────────────────
    if _vin_reader is not None:
        vin = await _read_vin_safely()
        if vin:
            try:
                profile: VehicleProfile = resolve_vehicle_model(vin)
            except Exception as exc:                          # noqa: BLE001
                logger.warning("scan_request: vehicle resolve failed for %s: %s", vin, exc)
            else:
                payload = profile.to_client_payload()
                session["vehicle"] = payload
                session["vin"] = vin
                session["vehicle_profile_id"] = profile.id
                await bus.publish("vehicle.resolved", payload)
                result["vehicle"] = payload
                result["set_vehicle"] = {"vehicle_id": profile.id, "vin": vin}

    await bus.publish("scan.requested", {"scan_type": scan_type, "session_id": session_id})

    if _engine is None:
        return result

    # ── engine-driven scan pipeline ─────────────────────────────
    dtcs = await _read_dtcs_safely()
    pids = await _read_pids_safely()

    state = _diagnostic_state(session_id)
    if dtcs:
        state["dtc_codes"] = list(dtcs)
    if pids:
        state["sensor_readings"] = list(pids)

    codes = [d.get("code", "?") for d in (dtcs or [])]
    synthetic = (
        f"Vehicle scanned. {len(dtcs or [])} DTCs found"
        + (f": {', '.join(codes)}" if codes else "")
        + ". Analyze these results."
    )
    state.setdefault("messages", []).append({"role": "user", "content": synthetic})

    state, engine_error = await _invoke_engine(state, session_id)
    session["diagnostic_state"] = state

    commands = _drain_pending_commands(state)
    ai_response = _build_ai_response(state)

    for cmd in commands:
        await bus.publish("bridge.command", cmd)
    await bus.publish("chat.ai_response", ai_response)

    result["dtcs"] = dtcs or []
    result["pids"] = pids or []
    result["synthetic_prompt"] = synthetic
    result["ai_response"] = ai_response
    result["commands"] = commands
    result["engine_error"] = engine_error
    return result


async def _read_vin_safely() -> str:
    """Invoke the registered VIN reader, tolerating sync/async and errors."""
    if _vin_reader is None:
        return ""
    try:
        outcome = _vin_reader()
        if hasattr(outcome, "__await__"):
            outcome = await outcome  # type: ignore[assignment]
        return str(outcome or "")
    except Exception as exc:                                  # noqa: BLE001
        logger.warning("scan_request: VIN reader raised: %s", exc)
        return ""


async def _read_dtcs_safely() -> list[dict[str, Any]]:
    """Invoke the registered DTC reader, tolerating sync/async and errors."""
    if _dtc_reader is None:
        return []
    try:
        outcome = _dtc_reader()
        if hasattr(outcome, "__await__"):
            outcome = await outcome  # type: ignore[assignment]
        return list(outcome or [])
    except Exception as exc:                                  # noqa: BLE001
        logger.warning("scan_request: DTC reader raised: %s", exc)
        return []


async def _read_pids_safely() -> list[dict[str, Any]]:
    """Invoke the registered PID reader, tolerating sync/async and errors."""
    if _pid_reader is None:
        return []
    try:
        outcome = _pid_reader()
        if hasattr(outcome, "__await__"):
            outcome = await outcome  # type: ignore[assignment]
        return list(outcome or [])
    except Exception as exc:                                  # noqa: BLE001
        logger.warning("scan_request: PID reader raised: %s", exc)
        return []


async def handle_part_selected(params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    part_uid = params.get("part_uid", "")
    await bus.publish("twin.part_selected", {"part_uid": part_uid})
    return {"status": "ok", "method": "part_selected", "part_uid": part_uid}


async def handle_feedback(params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    diagnosis_id = params.get("diagnosis_id", "")
    rating = params.get("rating")
    await bus.publish("feedback.received", {"diagnosis_id": diagnosis_id, "rating": rating})
    return {"status": "ok", "method": "feedback", "diagnosis_id": diagnosis_id}


async def dispatch(method: str, params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    """Route a validated request to its handler. Caller has checked the method exists."""
    match method:
        case "user_message":
            return await handle_user_message(params, bus)
        case "scan_request":
            return await handle_scan_request(params, bus)
        case "part_selected":
            return await handle_part_selected(params, bus)
        case "feedback":
            return await handle_feedback(params, bus)
        case _:
            raise KeyError(method)


async def handle_message(raw_text: str, bus: EventBus) -> dict[str, Any]:
    """Parse, validate, dispatch one WebSocket frame and return the response dict."""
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
        return _error(req_id, METHOD_NOT_FOUND, f"method '{method}' not found", data={"known": sorted(KNOWN_METHODS)})

    try:
        result = await dispatch(method, params, bus)
    except Exception as exc:                                # noqa: BLE001
        logger.exception("bridge: handler for %s failed", method)
        return _error(req_id, INTERNAL_ERROR, str(exc))

    return _result(req_id, result)


async def websocket_endpoint(ws: WebSocket) -> None:
    """Accept the connection and serve JSON-RPC requests until disconnect."""
    await ws.accept()
    bus = get_event_bus()
    client = f"{ws.client.host}:{ws.client.port}" if ws.client else "unknown"
    logger.info("bridge: client connected (%s)", client)

    try:
        while True:
            raw = await ws.receive_text()
            response = await handle_message(raw, bus)
            await ws.send_json(response)
    except WebSocketDisconnect:
        logger.info("bridge: client disconnected (%s)", client)
    except Exception:                                       # noqa: BLE001
        logger.exception("bridge: unexpected error for %s", client)
        try:
            await ws.close(code=1011)
        except RuntimeError:
            pass
