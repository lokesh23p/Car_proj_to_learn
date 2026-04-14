"""Integration tests for the WebSocket JSON-RPC bridge."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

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
    def test_user_message_round_trip(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "user_message",
                "params": {"text": "hello"},
                "id": 1,
            }))
            response = ws.receive_json()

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
            r = ws.receive_json()
        assert r["id"] == "scan-42"
        assert r["result"]["scan_type"] == "full"

    def test_part_selected_round_trip(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "part_selected",
                "params": {"part_uid": "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"},
                "id": 7,
            }))
            r = ws.receive_json()
        assert r["result"]["part_uid"] == "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"

    def test_feedback_round_trip(self, client: TestClient) -> None:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({
                "jsonrpc": "2.0",
                "method": "feedback",
                "params": {"diagnosis_id": "d-1", "rating": 5},
                "id": 9,
            }))
            r = ws.receive_json()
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
                r = ws.receive_json()
                assert r["id"] == i
                assert r["result"]["status"] == "ok"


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
