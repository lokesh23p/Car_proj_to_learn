from __future__ import annotations

import argparse
import asyncio
import json
from typing import Any


async def run(uri: str) -> dict[str, Any]:
    import websockets

    async with websockets.connect(uri) as ws:
        raise RuntimeError("use run_request(...)")


async def run_request(
    uri: str,
    *,
    method: str,
    params: dict[str, Any],
    request_id: int = 1,
    expect_sensor_push: bool = True,
) -> dict[str, Any]:
    import websockets

    async with websockets.connect(uri) as ws:
        if expect_sensor_push:
            # Consume one server-push notification to prove the 500ms stream is alive.
            raw = await ws.recv()
            msg = json.loads(raw)
            if isinstance(msg, dict) and msg.get("method") == "update_sensors":
                print(raw)

        req = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        await ws.send(json.dumps(req))
        while True:
            raw = await ws.recv()
            msg = json.loads(raw)
            # The bridge pushes `update_sensors` notifications every ~500ms.
            # We want the response to our request with `id=1`.
            if isinstance(msg, dict) and msg.get("id") == request_id:
                print(raw)
                return msg


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--uri", default="ws://127.0.0.1:8765/ws")
    parser.add_argument("--method", default="user_message", choices=["user_message", "scan_request"])
    args = parser.parse_args()
    if args.method == "scan_request":
        params = {"session_id": "runtime-check", "scan_type": "quick"}
    else:
        params = {"session_id": "runtime-check", "text": "Hello from runtime check"}
    asyncio.run(
        run_request(
            args.uri,
            method=args.method,
            params=params,
            request_id=1,
            expect_sensor_push=True,
        )
    )


if __name__ == "__main__":
    main()

