"""RUL agent — deterministic predictive-maintenance specialist."""
from __future__ import annotations

import logging
import time
from typing import Any

from backend.core.interfaces.agent_interface import AgentInterface
from backend.core.state import DiagnosticState
from backend.predictive.rul_engine import estimate_rul

logger = logging.getLogger("autodiag.agents.rul")

VISIBLE_CONFIDENCE_FLOOR = 0.60


class RulAgent(AgentInterface):
    """Compute backend-owned Remaining Useful Life estimates from telemetry."""

    name = "rul"

    def __init__(self, llm: Any | None = None, tools: dict[str, Any] | None = None) -> None:
        self.llm = llm
        self.tools = tools or {}

    async def execute(self, state: DiagnosticState) -> DiagnosticState:
        start = time.time()
        estimates = estimate_rul(state)
        visible = [
            estimate
            for estimate in estimates
            if float(estimate.get("confidence", 0.0)) >= VISIBLE_CONFIDENCE_FLOOR
        ]

        state["rul_estimates"] = estimates
        state["rul_last_updated"] = start
        if visible:
            state.setdefault("pending_commands", []).append(
                {"method": "show_rul_overlay", "params": {"estimates": visible}}
            )

        persist_status = await self._persist_if_available(state, estimates)
        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "estimate_rul",
                "inputs": {
                    "sensor_readings": len(state.get("sensor_readings") or []),
                    "sensor_history": len(state.get("sensor_history") or []),
                    "dtc_codes": [d.get("code") for d in state.get("dtc_codes") or []],
                },
                "outputs": {
                    "estimate_count": len(estimates),
                    "visible_count": len(visible),
                    "persist_status": persist_status,
                    "min_confidence": min(
                        (float(e.get("confidence", 0.0)) for e in estimates),
                        default=0.0,
                    ),
                },
            }
        )
        state["next_agent"] = "END"
        logger.info(
            "rul estimates computed session=%s estimates=%d visible=%d",
            state.get("session_id", "-"),
            len(estimates),
            len(visible),
        )
        return state

    async def _persist_if_available(
        self, state: DiagnosticState, estimates: list[dict[str, Any]]
    ) -> str:
        persister = self.tools.get("rul_persister")
        if persister is None:
            return "skipped_no_persister"
        try:
            result = await persister.run(
                {
                    "session_id": state.get("session_id"),
                    "vin": state.get("vin"),
                    "vehicle_profile_id": state.get("vehicle_profile_id"),
                    "estimates": estimates,
                }
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("rul persistence failed: %s", exc)
            return f"failed: {type(exc).__name__}"
        if isinstance(result, dict):
            return str(result.get("status") or "ok")
        return "ok"
