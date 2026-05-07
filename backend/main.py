"""AutoDiag FastAPI entrypoint.

Exposes:
    - GET  /health        liveness probe
    - WS   /ws            JSON-RPC 2.0 bridge (see backend/core/bridge.py)

Run locally:
    uvicorn backend.main:app --host 0.0.0.0 --port 8765 --reload
"""
from __future__ import annotations

import os
import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from backend.core.bridge import (
    websocket_endpoint,
    inject_simulator_fault,
    reset_simulator_fault,
    get_simulator_status,
    get_simulator_dtc_catalog,
    replace_simulator_dtc_selection,
    toggle_simulator_dtc,
    get_simulator,
    get_reader_status,
    set_engine,
    set_repair_replan_agent,
    set_age_client,
    set_vin_reader,
    set_dtc_reader,
    set_pid_reader,
    set_obd_error,
)
from backend.core.ace_scheduler import get_ace_scheduler
from backend.core.event_bus import get_event_bus
from backend.mcp_servers import build_mcp_tool_registry, list_mcp_servers
from backend.adapters.llm_router import get_router
from backend.core.engine import build_diagnostic_engine
from backend.agents.troubleshoot_agent import TroubleshootAgent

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

    # ── Runtime LangGraph engine injection (fail-soft) ──────────────────────
    # The bridge runs Phase 1 stub handlers until an engine is installed.
    # In production we build router + tool registry + compiled engine here.
    try:
        router = get_router()
        await router.health_check()
        logger.info("LLM backend startup status: %s", router.readiness_snapshot())
        tools = build_mcp_tool_registry()
        engine = build_diagnostic_engine(llm_router=router, tools=tools)
        replan_agent = TroubleshootAgent(llm=router, tools=tools)
    except Exception as exc:  # noqa: BLE001 — fail-soft startup
        logger.exception(
            "Engine init failed; bridge will run in stub mode. "
            "Missing env/deps? error=%s: %s",
            type(exc).__name__,
            exc,
        )
        set_engine(None)
        set_repair_replan_agent(None)
    else:
        set_engine(engine)
        set_repair_replan_agent(replan_agent)
        logger.info("LangGraph engine installed into bridge")

    # ── Apache AGE client injection (fail-soft) ─────────────────────────────
    _age_client_instance = None
    if _kg_bypass_enabled():
        logger.info(
            "Knowledge graph bypass enabled "
            "(AUTODIAG_BYPASS_KNOWLEDGE_GRAPH=1); skipping AGE client startup",
        )
        set_age_client(None, None)
    else:
        _db_dsn = os.getenv(
            "DATABASE_URL",
            "postgresql://autodiag:autodiag@localhost:5432/autodiag",
        )
        try:
            from backend.knowledge_graph.age_client import AsyncAGEClient
            from backend.knowledge_graph.bayesian_updater import BayesianKGUpdater

            _age_client_instance = AsyncAGEClient(dsn=_db_dsn)
            await _age_client_instance.open()
            set_age_client(_age_client_instance, BayesianKGUpdater(_age_client_instance))
            logger.info("Apache AGE client connected (%s)", _db_dsn.split("@")[-1])
            get_ace_scheduler().start(_age_client_instance)
        except Exception as exc:  # noqa: BLE001 — fail-soft: bridge runs without KG writes
            logger.warning(
                "AGE client init failed; feedback will not update KG. error=%s: %s",
                type(exc).__name__,
                exc,
            )
            set_age_client(None, None)

    # ── Bridge VIN/DTC/PID reader injection (simulator-first dev) ──────────
    #
    # bridge.py supports injectable readers, but they must be installed at
    # runtime so scan_request can populate VIN/DTC/PID regardless of whether
    # the LangGraph engine initialised successfully.
    use_sim = os.getenv("AUTODIAG_USE_SIMULATOR", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    if use_sim:
        sim = get_simulator()
        sim.reset_active_dtcs()

        def _vin_reader() -> str:
            return sim.read_vin()

        def _dtc_reader() -> list[dict]:
            # Read-only safety: Mode 03/07 only (no clears, no UDS writes).
            return sim.get_active_dtc_records()

        def _pid_reader() -> list[dict]:
            import math
            import time

            # Keep this list small and safe: Mode 01 only.
            pid_plan = [
                ("0C", "rpm"),
                ("05", "coolant_temp"),
                ("0F", "intake_air_temp"),
                ("11", "throttle"),
                ("04", "engine_load"),
                ("10", "maf"),
                ("42", "control_module_voltage"),
            ]
            pid_units = {
                "04": "%",
                "05": "°C",
                "0C": "rpm",
                "0F": "°C",
                "10": "g/s",
                "11": "%",
                "42": "V",
            }
            ts = time.time()
            out: list[dict] = []
            for pid, name in pid_plan:
                raw = sim.read_pid(pid)
                value = None if (isinstance(raw, float) and math.isnan(raw)) else float(raw)
                out.append(
                    {
                        "pid": pid,
                        "name": name,
                        "value": value,
                        "unit": pid_units.get(pid, ""),
                        "timestamp": ts,
                    }
                )
            return out

        set_vin_reader(_vin_reader)
        set_dtc_reader(_dtc_reader)
        set_pid_reader(_pid_reader)
        logger.info("Bridge OBD readers installed (simulator-first)")
    else:
        # ── Real ELM327 hardware ────────────────────────────────────────────
        import json as _json
        import math as _math
        import time as _time

        _obd_port = os.getenv("OBD_PORT", "COM3")
        _obd_baud = int(os.getenv("OBD_BAUDRATE", "38400"))
        _obd_client = None

        try:
            from backend.services.connector.elm327_client import ELM327Client
            _obd_client = ELM327Client(port=_obd_port, baud=_obd_baud)
            _obd_client._init_adapter()
            logger.info("ELM327 adapter connected: port=%s baud=%d", _obd_port, _obd_baud)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "ELM327 adapter init failed on %s — %s: %s",
                _obd_port, type(exc).__name__, exc,
            )
            set_obd_error(f"OBD adapter unavailable on {_obd_port}: {exc}")
            set_vin_reader(None)
            set_dtc_reader(None)
            set_pid_reader(None)
        else:
            # Load DTC catalog for metadata enrichment (code → description/severity)
            _dtc_meta: dict[str, dict] = {}
            _catalog_path = os.path.join(
                os.path.dirname(__file__), "services", "connector", "dtc_catalog.json"
            )
            try:
                with open(_catalog_path) as _f:
                    _dtc_meta = {
                        e["code"]: e
                        for e in _json.load(_f).get("dtcs", [])
                    }
            except Exception as exc:  # noqa: BLE001
                logger.warning("dtc_catalog.json load failed: %s", exc)

            _pid_plan = [
                ("0C", "rpm"),
                ("05", "coolant_temp"),
                ("0F", "intake_air_temp"),
                ("11", "throttle"),
                ("04", "engine_load"),
                ("10", "maf"),
                ("42", "control_module_voltage"),
            ]
            _pid_units = {
                "04": "%", "05": "°C", "0C": "rpm",
                "0F": "°C", "10": "g/s", "11": "%", "42": "V",
            }

            def _vin_reader() -> str:
                return _obd_client.read_vin()

            def _dtc_reader() -> list[dict]:
                stored = _obd_client.read_dtcs()
                pending = _obd_client.read_pending_dtcs()
                seen: set[str] = set()
                out: list[dict] = []
                for code in stored:
                    meta = _dtc_meta.get(code, {})
                    out.append({
                        "code": code,
                        "description": str(meta.get("description") or ""),
                        "severity": str(meta.get("severity") or "medium"),
                        "pending": False,
                        "permanent": False,
                        "status": "stored",
                    })
                    seen.add(code)
                for code in pending:
                    if code in seen:
                        continue
                    meta = _dtc_meta.get(code, {})
                    out.append({
                        "code": code,
                        "description": str(meta.get("description") or ""),
                        "severity": str(meta.get("severity") or "medium"),
                        "pending": True,
                        "permanent": False,
                        "status": "pending",
                    })
                return out

            def _pid_reader() -> list[dict]:
                ts = _time.time()
                out: list[dict] = []
                for pid, name in _pid_plan:
                    raw = _obd_client.read_pid(pid)
                    value = None if (_math.isnan(raw) if isinstance(raw, float) else False) else float(raw)
                    out.append({
                        "pid": pid,
                        "name": name,
                        "value": value,
                        "unit": _pid_units.get(pid, ""),
                        "timestamp": ts,
                    })
                return out

            set_vin_reader(_vin_reader)
            set_dtc_reader(_dtc_reader)
            set_pid_reader(_pid_reader)
            logger.info("Bridge OBD readers installed (real ELM327: port=%s)", _obd_port)

    logger.info("AutoDiag backend ready")
    yield
    logger.info("AutoDiag backend shutting down")
    set_engine(None)
    set_repair_replan_agent(None)
    set_vin_reader(None)
    set_dtc_reader(None)
    set_pid_reader(None)
    set_obd_error(None)
    if not use_sim and _obd_client is not None:  # type: ignore[possibly-undefined]
        try:
            _obd_client.disconnect()
            logger.info("ELM327 adapter disconnected")
        except Exception as exc:  # noqa: BLE001
            logger.warning("ELM327 disconnect error: %s", exc)
    await get_ace_scheduler().stop()
    set_age_client(None, None)
    if _age_client_instance is not None:
        await _age_client_instance.close()
        logger.info("Apache AGE client closed")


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


# ── Debug / development endpoints ─────────────────────────────────────────────

class FaultRequest(BaseModel):
    fault_name: str


class DtcSelectionItem(BaseModel):
    code: str
    statuses: list[str]


class DtcSelectionRequest(BaseModel):
    selection: list[DtcSelectionItem]


class DtcToggleRequest(BaseModel):
    code: str
    status: str
    enabled: bool


ALLOWED_FAULTS = frozenset({"overheat", "misfire", "lean", "reset"})


@app.post("/debug/inject_fault")
async def debug_inject_fault(req: FaultRequest) -> dict[str, str]:
    """Inject a named fault into the ELM327 simulator.

    Available fault names:
    - ``overheat``  — coolant climbs 92 → 120 °C over 30 s
    - ``misfire``   — RPM jitter ±150, MAF intermittently drops
    - ``lean``      — short-fuel-trim ramps to +25 % over 20 s
    - ``reset``     — clear any active fault, return to baseline

    Only available in development (not behind auth in Phase 3; will be
    gated behind an API key in Phase 5).
    """
    fault = req.fault_name.strip().lower()
    if fault not in ALLOWED_FAULTS:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=422,
            detail=f"Unknown fault '{fault}'. Allowed: {sorted(ALLOWED_FAULTS)}",
        )
    if fault == "reset":
        reset_simulator_fault()
    else:
        inject_simulator_fault(fault)
    return {"status": "ok", "fault": fault}


@app.get("/debug/simulator_status")
async def debug_simulator_status() -> dict[str, object]:
    """Return the current simulator state (active fault, etc.)."""
    return get_simulator_status()


@app.get("/debug/dtc_catalog")
async def debug_dtc_catalog() -> dict[str, object]:
    """Return simulator DTC catalog + active stored/pending selections."""
    return {
        "simulator": True,
        **get_simulator_dtc_catalog(),
    }


@app.post("/debug/dtc_selection")
async def debug_set_dtc_selection(req: DtcSelectionRequest) -> dict[str, object]:
    """Replace active simulator DTC selection from a multi-select payload."""
    from fastapi import HTTPException

    stored: list[str] = []
    pending: list[str] = []

    for item in req.selection:
        code = item.code.strip().upper()
        statuses = {s.strip().lower() for s in item.statuses}
        if not statuses:
            continue
        bad = statuses - {"stored", "pending"}
        if bad:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid statuses for {code}: {sorted(bad)}",
            )
        if "stored" in statuses:
            stored.append(code)
        if "pending" in statuses:
            pending.append(code)

    try:
        payload = replace_simulator_dtc_selection(stored, pending)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {"status": "ok", "simulator": True, **payload}


@app.post("/debug/dtc_toggle")
async def debug_toggle_dtc(req: DtcToggleRequest) -> dict[str, object]:
    """Toggle one DTC ON/OFF in stored/pending for quick debug workflows."""
    from fastapi import HTTPException

    try:
        payload = toggle_simulator_dtc(
            code=req.code,
            status=req.status,
            enabled=req.enabled,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {"status": "ok", "simulator": True, **payload}


@app.get("/debug/bridge_status")
async def debug_bridge_status() -> dict[str, object]:
    """Return bridge wiring status for local debugging."""
    import backend.core.bridge as bridge_mod
    return {
        "bridge_file": getattr(bridge_mod, "__file__", "unknown"),
        "readers": get_reader_status(),
    }


@app.post("/debug/run_reflection")
async def debug_run_reflection() -> dict[str, object]:
    """Manually trigger ACE reflection. Returns proposal count and IDs."""
    from fastapi import HTTPException

    scheduler = get_ace_scheduler()
    if scheduler._age_client is None:
        raise HTTPException(
            status_code=503,
            detail={"status": "error", "error": "AGE client not available"},
        )
    status = await scheduler.run_now("manual")
    return {
        "trigger": status.last_trigger,
        "status": status.last_status,
        "proposals_count": status.last_proposals_count,
        "proposal_ids": status.last_proposal_ids,
        "error": status.last_error,
    }


@app.get("/debug/reflection_status")
async def debug_reflection_status() -> dict[str, object]:
    """Return last ACE reflection run metadata."""
    status = get_ace_scheduler().get_status()
    return {
        "last_run_at": status.last_run_at,
        "last_trigger": status.last_trigger,
        "last_proposals_count": status.last_proposals_count,
        "last_proposal_ids": status.last_proposal_ids,
        "last_status": status.last_status,
        "last_error": status.last_error,
        "outcome_counter": status.outcome_counter,
        "last_curation_status": status.last_curation_status,
        "last_curated_count": status.last_curated_count,
        "last_curator_approved_count": status.last_curator_approved_count,
        "last_curator_rejected_count": status.last_curator_rejected_count,
        "last_curator_gate_failures": status.last_curator_gate_failures,
        "last_curation_error": status.last_curation_error,
    }
