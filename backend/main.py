"""AutoDiag FastAPI entrypoint.

Exposes:
    - GET  /health        liveness probe
    - WS   /ws            JSON-RPC 2.0 bridge (see backend/core/bridge.py)

Run locally:
    uvicorn backend.main:app --host 0.0.0.0 --port 8765 --reload
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from backend.core.bridge import websocket_endpoint
from backend.core.event_bus import get_event_bus
from backend.mcp_servers import list_mcp_servers

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("autodiag")

ALLOWED_ORIGINS = [
    "http://localhost:1420",     # Tauri dev
    "http://localhost:3000",     # Next.js dev
    "tauri://localhost",         # Tauri prod webview
]


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Startup / shutdown hooks."""
    get_event_bus()                            # eager-init the singleton
    for srv in list_mcp_servers():
        logger.info(
            "MCP server registered: name=%s tools=[%s]",
            srv["name"],
            srv["tools"],
        )
    logger.info("AutoDiag backend ready")
    yield
    logger.info("AutoDiag backend shutting down")


app = FastAPI(
    title="AutoDiag Backend",
    version="0.1.0",
    description="Agentic AI & 3D Digital Twin Vehicle Diagnostic Platform — API",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe. Returns ``{"status": "ok"}``."""
    return {"status": "ok", "service": "autodiag-backend", "version": "0.1.0"}


@app.websocket("/ws")
async def ws_route(websocket: WebSocket) -> None:
    """WebSocket bridge — delegates to the JSON-RPC handler."""
    await websocket_endpoint(websocket)
