"""Integration tests for the WebSocket JSON-RPC bridge."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend.core import bridge as bridge_mod
from backend.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


class TestHealth:
    def test_health_returns_ok(self, client: TestClient) -> None:
        r = client.get("/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"
        assert body["service"] == "autodiag-backend"


class TestWebSocketBridge:
    @staticmethod
    def _recv_response(ws: object, expected_id: object) -> dict:
        """Receive frames until the JSON-RPC response with expected id arrives."""
        for _ in range(25):
            msg = ws.receive_json()  # type: ignore[attr-defined]
            if msg.get("id") == expected_id:
                return msg
        raise AssertionError(f"did not receive JSON-RPC response id={expected_id!r}")

    def test_user_message_round_trip(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "user_message",
                "params": {"text": "hello"},
                "id": 1,
            }))
            response = self._recv_response(ws, 1)

        assert response["jsonrpc"] == "2.0"
        assert response["id"] == 1
        assert "result" in response
        assert response["result"]["status"] == "ok"
        assert response["result"]["method"] == "user_message"
        assert response["result"]["received_chars"] == 5

    def test_scan_request_round_trip(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "scan_request",
                "params": {"scan_type": "full"},
                "id": "scan-42",
            }))
            r = self._recv_response(ws, "scan-42")
        assert r["id"] == "scan-42"
        assert r["result"]["scan_type"] == "full"

    def test_scan_request_emits_push_events_with_engine(self, client: TestClient) -> None:
        """scan_request must produce visible server-push events, not just an RPC result."""

        class FakeEngine:
            async def ainvoke(self, state: dict, config: object | None = None) -> dict:
                state.setdefault("messages", []).append(
                    {"role": "assistant", "content": "Scan analysis complete."}
                )
                state["diagnoses"] = [
                    {
                        "id": "d-1",
                        "cause": "Cylinder 1 misfire likely from spark plug",
                        "confidence": 0.91,
                        "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"],
                        "severity": "medium",
                        "recommended_action": "Inspect/replace spark plug",
                        "safety_critical": False,
                    }
                ]
                state["repair_steps"] = [
                    {
                        "index": 1,
                        "instruction": "Remove engine cover.",
                        "tools": [],
                        "torque_nm": None,
                        "warning": None,
                        "estimated_minutes": 2,
                        "part_uids": ["PWR.ENG.COVER.MAIN.TOP"],
                        "3d_action": "highlight",
                        "outcome": None,
                    }
                ]
                state["next_agent"] = "END"
                state.setdefault("pending_commands", [])
                return state

        # Ensure engine + readers are installed for this test, regardless of
        # whether FastAPI startup succeeded in the test environment.
        bridge_mod.SESSION_STORE.clear()
        bridge_mod.set_engine(FakeEngine())
        bridge_mod.set_vin_reader(lambda: "")
        bridge_mod.set_dtc_reader(
            lambda: [
                {
                    "code": "P0301",
                    "description": "Cylinder 1 Misfire",
                    "severity": "warning",
                    "pending": False,
                    "permanent": False,
                }
            ]
        )
        bridge_mod.set_pid_reader(lambda: [])

        try:
            with client.websocket_connect("/ws") as ws:
                ws.send_text(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "method": "scan_request",
                            "params": {"scan_type": "quick", "session_id": "sess-ws-1"},
                            "id": "scan-push-1",
                        }
                    )
                )

                saw_response = False
                saw_scan_complete = False
                saw_ai_response = False
                saw_start_workflow = False

                for _ in range(60):
                    msg = ws.receive_json()
                    if msg.get("id") == "scan-push-1":
                        saw_response = True
                        continue
                    if msg.get("method") == "scan_complete":
                        saw_scan_complete = True
                        continue
                    if msg.get("method") == "ai_response":
                        saw_ai_response = True
                        continue
                    if msg.get("method") == "start_workflow":
                        saw_start_workflow = True
                        continue
                    if saw_response and saw_scan_complete and saw_ai_response and saw_start_workflow:
                        break

        finally:
            bridge_mod.SESSION_STORE.clear()
            bridge_mod.set_engine(None)
            bridge_mod.set_vin_reader(None)
            bridge_mod.set_dtc_reader(None)
            bridge_mod.set_pid_reader(None)

        assert saw_response, "expected JSON-RPC scan_request response"
        assert saw_scan_complete, "expected server-push scan_complete"
        assert saw_ai_response, "expected server-push ai_response"
        assert saw_start_workflow, "expected start_workflow when repair_steps exist"

    def test_part_selected_round_trip(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "part_selected",
                "params": {"part_uid": "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"},
                "id": 7,
            }))
            r = self._recv_response(ws, 7)
        assert r["result"]["part_uid"] == "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"

    def test_feedback_round_trip(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "feedback",
                "params": {"diagnosis_id": "d-1", "rating": 5},
                "id": 9,
            }))
            r = self._recv_response(ws, 9)
        assert r["result"]["diagnosis_id"] == "d-1"

    def test_multiple_messages_on_same_connection(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            for i in range(3):
                ws.send_text(json.dumps({
                    "jsonrpc": "2.0",
                    "method": "user_message",
                    "params": {"text": f"msg-{i}"},
                    "id": i,
                }))
                r = self._recv_response(ws, i)
                assert r["id"] == i
                assert r["result"]["status"] == "ok"

    def test_start_repair_workflow_reopens_existing_steps(self, client: TestClient) -> None:
        session_id = "sess-repair-reopen"
        bridge_mod.SESSION_STORE.clear()
        bridge_mod.set_engine(None)
        bridge_mod.get_session(session_id)["diagnostic_state"] = {
            "session_id": session_id,
            "diagnoses": [
                {
                    "id": "d-1",
                    "cause": "Vacuum leak at intake gasket",
                    "confidence": 0.86,
                    "affected_part_uids": ["PWR.ENG.INTAKE.GASKET.BANK1"],
                    "root_cause_part_uid": "PWR.ENG.INTAKE.GASKET.BANK1",
                }
            ],
            "dtc_codes": [{"code": "P0171"}],
            "repair_steps": [
                {
                    "index": 1,
                    "instruction": "Smoke test intake system.",
                    "tools": ["smoke machine"],
                    "torque_nm": None,
                    "warning": None,
                    "estimated_minutes": 10,
                    "part_uids": ["PWR.ENG.INTAKE.GASKET.BANK1"],
                    "3d_action": "focus",
                    "outcome": None,
                }
            ],
            "pending_commands": [],
            "messages": [],
            "audit_log": [],
            "feedback_history": [],
            "next_agent": "END",
        }

        try:
            with client.websocket_connect("/ws") as ws:
                ws.send_text(json.dumps({
                    "jsonrpc": "2.0",
                    "method": "start_repair_workflow",
                    "params": {"session_id": session_id, "diagnosis_id": "d-1"},
                    "id": "start-reopen-1",
                }))

                saw_workflow = False
                response: dict | None = None
                for _ in range(30):
                    msg = ws.receive_json()
                    if msg.get("method") == "start_workflow":
                        saw_workflow = True
                        continue
                    if msg.get("id") == "start-reopen-1":
                        response = msg
                        if saw_workflow:
                            break
                assert saw_workflow, "expected start_workflow push event"
                assert response is not None, "expected JSON-RPC response"
                result = response["result"]
                assert result["started"] is True
                assert result["reused_existing"] is True
                assert result["step_count"] == 1
                assert result["sequence_id"] == "air_filter_replacement"
        finally:
            bridge_mod.SESSION_STORE.clear()
            bridge_mod.set_engine(None)

    def test_start_repair_workflow_generates_steps_when_missing(self, client: TestClient) -> None:
        class FakeEngine:
            async def ainvoke(self, state: dict, config: object | None = None) -> dict:
                assert state.get("next_agent") == "troubleshoot"
                state.setdefault("messages", []).append(
                    {"role": "assistant", "content": "Starting guided repair workflow."}
                )
                state["repair_steps"] = [
                    {
                        "index": 1,
                        "instruction": "Inspect gasket for leaks.",
                        "tools": ["flashlight"],
                        "torque_nm": None,
                        "warning": None,
                        "estimated_minutes": 6,
                        "part_uids": ["PWR.ENG.INTAKE.GASKET.BANK1"],
                        "3d_action": "focus",
                        "outcome": None,
                    }
                ]
                state["next_agent"] = "END"
                state.setdefault("pending_commands", [])
                return state

        session_id = "sess-repair-generate"
        bridge_mod.SESSION_STORE.clear()
        bridge_mod.set_engine(FakeEngine())
        bridge_mod.get_session(session_id)["diagnostic_state"] = {
            "session_id": session_id,
            "diagnoses": [
                {
                    "id": "d-1",
                    "cause": "Vacuum leak at intake gasket",
                    "confidence": 0.86,
                    "affected_part_uids": ["PWR.ENG.INTAKE.GASKET.BANK1"],
                    "root_cause_part_uid": "PWR.ENG.INTAKE.GASKET.BANK1",
                }
            ],
            "dtc_codes": [{"code": "P0171"}],
            "repair_steps": [],
            "pending_commands": [],
            "messages": [],
            "audit_log": [],
            "feedback_history": [],
            "next_agent": "END",
        }

        try:
            with client.websocket_connect("/ws") as ws:
                ws.send_text(json.dumps({
                    "jsonrpc": "2.0",
                    "method": "start_repair_workflow",
                    "params": {"session_id": session_id, "diagnosis_id": "d-1"},
                    "id": "start-generate-1",
                }))

                saw_workflow = False
                response: dict | None = None
                for _ in range(40):
                    msg = ws.receive_json()
                    if msg.get("method") == "start_workflow":
                        saw_workflow = True
                        continue
                    if msg.get("id") == "start-generate-1":
                        response = msg
                        if saw_workflow:
                            break
                assert saw_workflow, "expected generated start_workflow event"
                assert response is not None, "expected JSON-RPC response"
                result = response["result"]
                assert result["started"] is True
                assert result["reused_existing"] is False
                assert result["step_count"] == 1
                assert result["sequence_id"] == "air_filter_replacement"
        finally:
            bridge_mod.SESSION_STORE.clear()
            bridge_mod.set_engine(None)

    def test_start_repair_workflow_unknown_diagnosis_is_safe(self, client: TestClient) -> None:
        session_id = "sess-repair-invalid"
        bridge_mod.SESSION_STORE.clear()
        bridge_mod.set_engine(None)
        bridge_mod.get_session(session_id)["diagnostic_state"] = {
            "session_id": session_id,
            "diagnoses": [
                {"id": "d-known", "cause": "Known diagnosis", "confidence": 0.8}
            ],
            "repair_steps": [],
            "pending_commands": [],
            "messages": [],
            "audit_log": [],
            "feedback_history": [],
            "next_agent": "END",
        }

        try:
            with client.websocket_connect("/ws") as ws:
                ws.send_text(json.dumps({
                    "jsonrpc": "2.0",
                    "method": "start_repair_workflow",
                    "params": {"session_id": session_id, "diagnosis_id": "d-missing"},
                    "id": "start-invalid-1",
                }))
                response = self._recv_response(ws, "start-invalid-1")
        finally:
            bridge_mod.SESSION_STORE.clear()
            bridge_mod.set_engine(None)

        result = response["result"]
        assert result["started"] is False
        assert result["reused_existing"] is False
        assert result["step_count"] == 0
        assert result["error"]["code"] == "invalid_params"


class TestWebSocketErrors:
    def test_invalid_json_returns_parse_error(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text("not json {{{")
            r = ws.receive_json()
        assert "error" in r
        assert r["error"]["code"] == -32700
        assert r["id"] is None

    def test_missing_jsonrpc_field_returns_invalid_request(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"method": "user_message", "id": 1}))
            r = ws.receive_json()
        assert r["error"]["code"] == -32600

    def test_wrong_jsonrpc_version_returns_invalid_request(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"jsonrpc": "1.0", "method": "user_message", "id": 1}))
            r = ws.receive_json()
        assert r["error"]["code"] == -32600

    def test_missing_id_returns_invalid_request(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"jsonrpc": "2.0", "method": "user_message"}))
            r = ws.receive_json()
        assert r["error"]["code"] == -32600

    def test_unknown_method_returns_method_not_found(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "do_the_thing",
                "params": {},
                "id": 1,
            }))
            r = ws.receive_json()
        assert r["error"]["code"] == -32601
        assert r["id"] == 1
        assert "known" in r["error"]["data"]

    def test_array_params_returns_invalid_params(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "user_message",
                "params": ["hello"],
                "id": 1,
            }))
            r = ws.receive_json()
        assert r["error"]["code"] == -32602


class TestEventBusFanout:
    @pytest.mark.asyncio
    async def test_publish_reaches_subscribers(self) -> None:
        from backend.core.event_bus import EventBus

        bus = EventBus()
        seen: list[tuple[str, dict]] = []

        async def handler(subject: str, payload: dict) -> None:
            seen.append((subject, payload))

        await bus.subscribe("test.subject", handler)
        await bus.publish("test.subject", {"x": 1})

        assert seen == [("test.subject", {"x": 1})]
        assert bus.subscriber_count("test.subject") == 1

    @pytest.mark.asyncio
    async def test_handler_exceptions_are_isolated(self) -> None:
        from backend.core.event_bus import EventBus

        bus = EventBus()
        good: list[int] = []

        async def bad(_s: str, _p: dict) -> None:
            raise RuntimeError("boom")

        async def good_handler(_s: str, _p: dict) -> None:
            good.append(1)

        await bus.subscribe("s", bad)
        await bus.subscribe("s", good_handler)
        await bus.publish("s", {})         # must not raise

        assert good == [1]
