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

    def test_repair_completed_round_trip(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "repair_completed",
                "params": {
                    "diagnosis_id": "diag-test-1",
                    "outcome": "success",
                    "session_id": "sess-test",
                    "step_outcomes": [{"index": 1, "outcome": "pass"}],
                },
                "id": 20,
            }))
            r = self._recv_response(ws, 20)
        assert r["result"]["status"] == "ok"
        assert r["result"]["diagnosis_id"] == "diag-test-1"
        assert r["result"]["outcome"] == "success"

    def test_repair_completed_partial_outcome(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "repair_completed",
                "params": {
                    "diagnosis_id": "diag-test-2",
                    "outcome": "partial",
                    "session_id": "sess-test",
                    "step_outcomes": [
                        {"index": 1, "outcome": "pass"},
                        {"index": 2, "outcome": "skip"},
                    ],
                },
                "id": 21,
            }))
            r = self._recv_response(ws, 21)
        assert r["result"]["status"] == "ok"
        assert r["result"]["outcome"] == "partial"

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
            "active_repair_diagnosis_id": "d-1",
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

    def test_start_repair_workflow_runtime_mode_omits_sequence_id(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class FakeEngine:
            async def ainvoke(self, state: dict, config: object | None = None) -> dict:
                state["repair_steps"] = [
                    {
                        "index": 1,
                        "instruction": "Remove coil.",
                        "tools": ["10mm socket"],
                        "torque_nm": 10,
                        "warning": None,
                        "estimated_minutes": 3,
                        "part_uids": ["PWR.ENG.IGN.CYLHEAD.COIL.CYL1"],
                        "3d_action": "explode",
                        "motion": [
                            {
                                "part_uid": "PWR.ENG.IGN.CYLHEAD.COIL.CYL1",
                                "removal_axis": [0.0, 1.0, 0.0],
                                "explosion_distance": 0.18,
                            }
                        ],
                        "outcome": None,
                    }
                ]
                state["next_agent"] = "END"
                state.setdefault("pending_commands", [])
                return state

        monkeypatch.setenv("AUTODIAG_RUNTIME_TROUBLESHOOT", "1")
        session_id = "sess-repair-runtime"
        bridge_mod.SESSION_STORE.clear()
        bridge_mod.set_engine(FakeEngine())
        bridge_mod.get_session(session_id)["diagnostic_state"] = {
            "session_id": session_id,
            "diagnoses": [
                {
                    "id": "d-1",
                    "cause": "Ignition coil fault",
                    "confidence": 0.9,
                    "affected_part_uids": ["PWR.ENG.IGN.CYLHEAD.COIL.CYL1"],
                    "root_cause_part_uid": "PWR.ENG.IGN.CYLHEAD.COIL.CYL1",
                }
            ],
            "dtc_codes": [{"code": "P0301"}],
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
                    "id": "start-runtime-1",
                }))
                response = self._recv_response(ws, "start-runtime-1")
        finally:
            bridge_mod.SESSION_STORE.clear()
            bridge_mod.set_engine(None)

        result = response["result"]
        assert result["started"] is True
        assert result["sequence_id"] is None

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


class TestMultiDiagnosisRepair:
    """End-to-end: repair workflow correctly scopes to each diagnosis card."""

    def setup_method(self) -> None:
        bridge_mod.SESSION_STORE.clear()

    DIAG_1: dict = {
        "id": "diag-001",
        "summary": "Oil pressure sensor failure",
        "root_cause_part_uid": "PWR.ENG.OIL.SENSOR",
        "confidence": 0.87,
        "evidence": ["P0520 critical"],
        "alternatives": [],
        "recommended_action": "Replace oil pressure sensor",
    }
    DIAG_2: dict = {
        "id": "diag-002",
        "summary": "Fuel pump circuit malfunction",
        "root_cause_part_uid": "PWR.FUEL.PUMP",
        "confidence": 0.75,
        "evidence": ["P0230 warning"],
        "alternatives": [],
        "recommended_action": "Check fuel pump relay",
    }

    @staticmethod
    def _send(ws: object, method: str, params: dict, req_id: object) -> dict:
        import json as _json
        ws.send_text(_json.dumps({  # type: ignore[attr-defined]
            "jsonrpc": "2.0", "method": method, "params": params, "id": req_id,
        }))
        for _ in range(30):
            msg = ws.receive_json()  # type: ignore[attr-defined]
            if msg.get("id") == req_id:
                return msg
        raise AssertionError(f"No response for id={req_id!r}")

    def _seed_two_diagnoses(self, session_id: str = "default") -> None:
        session = bridge_mod.get_session(session_id)
        state = bridge_mod._diagnostic_state(session_id)
        state["diagnoses"] = [self.DIAG_1, self.DIAG_2]
        state["repair_steps"] = [
            {"index": 1, "instruction": "Inspect oil sensor wiring", "outcome": "pass"},
        ]
        state["active_repair_diagnosis_id"] = "diag-001"
        session["diagnostic_state"] = state

    def test_completing_first_repair_clears_steps(self, client: TestClient) -> None:
        """repair_completed for diag-001 must clear state so diag-002 gets fresh steps."""
        self._seed_two_diagnoses()
        with client.websocket_connect("/ws") as ws:
            resp = self._send(ws, "repair_completed", {
                "session_id": "default",
                "diagnosis_id": "diag-001",
                "outcome": "success",
            }, req_id="rc-1")
        assert resp["result"]["status"] == "ok"

        state = bridge_mod._diagnostic_state("default")
        assert state.get("active_repair_diagnosis_id") is None
        assert state.get("repair_steps") in ([], None)

    def test_starting_second_repair_does_not_reuse_first_steps(self, client: TestClient) -> None:
        """start_repair_workflow for diag-002 after diag-001 was active must NOT reuse diag-001 steps."""
        self._seed_two_diagnoses()
        with client.websocket_connect("/ws") as ws:
            resp = self._send(ws, "start_repair_workflow", {
                "session_id": "default",
                "diagnosis_id": "diag-002",
                "root_cause_part_uid": "PWR.FUEL.PUMP",
            }, req_id="srw-1")

        result = resp["result"]
        assert result.get("reused_existing") is not True, (
            "Should not return diag-001 steps as cached for diag-002"
        )

    def test_same_diagnosis_reuse_still_works(self, client: TestClient) -> None:
        """Requesting workflow for the already-active diagnosis returns cached steps."""
        self._seed_two_diagnoses()
        with client.websocket_connect("/ws") as ws:
            resp = self._send(ws, "start_repair_workflow", {
                "session_id": "default",
                "diagnosis_id": "diag-001",
            }, req_id="srw-2")

        assert resp["result"]["reused_existing"] is True
        assert resp["result"]["step_count"] == 1
