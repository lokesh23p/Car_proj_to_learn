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

Routing is a ``match``/``case`` over the method name. Each handler is a
stub returning ``{"status": "ok", ...}`` until the agent layer is wired in.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from backend.core.event_bus import EventBus, get_event_bus

logger = logging.getLogger(__name__)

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


# ── Stub handlers ─────────────────────────────────────────────────
# Each returns the dict that becomes the JSON-RPC `result` field. Real
# implementations will dispatch into the LangGraph engine in Phase 3.

async def handle_user_message(params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    text = params.get("text", "")
    await bus.publish("chat.user_message", {"text": text, "params": params})
    return {"status": "ok", "method": "user_message", "received_chars": len(text)}


async def handle_scan_request(params: dict[str, Any], bus: EventBus) -> dict[str, Any]:
    scan_type = params.get("scan_type", "quick")
    await bus.publish("scan.requested", {"scan_type": scan_type})
    return {"status": "ok", "method": "scan_request", "scan_type": scan_type}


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
