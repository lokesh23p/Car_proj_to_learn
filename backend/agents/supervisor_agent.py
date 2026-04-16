"""Supervisor agent — classifies the technician's intent and routes to a specialist.

The supervisor is the entry node of the LangGraph engine. It performs a
single short LLM call to map the most recent user message onto one of six
intents (``scan``, ``diagnostic``, ``troubleshoot``, ``sensor``,
``knowledge``, ``end``) and writes the result to ``state['next_agent']``.

Routing rules (per ``langgraph-agents`` skill §"Supervisor routing logic"):

- Unknown / unparseable intent → fall back to ``knowledge`` (safe: it answers
  rather than acting on the vehicle).
- ``end`` is normalized to the ``NextAgent`` literal ``"END"`` so the
  StateGraph router in ``backend/core/engine.py`` can terminate cleanly.
- ``scan`` is emitted verbatim; the engine handles it by initiating a fresh
  OBD scan rather than dispatching to a specialist agent.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

from backend.core.interfaces.agent_interface import AgentInterface
from backend.core.state import DiagnosticState

logger = logging.getLogger("autodiag.agents.supervisor")


VALID_INTENTS: frozenset[str] = frozenset(
    {"scan", "diagnostic", "troubleshoot", "sensor", "knowledge", "end"}
)
DEFAULT_INTENT = "knowledge"


SUPERVISOR_PROMPT = """You are the supervisor for an automotive diagnostic AI.
Your only job is to classify the technician's latest message and route it to
the correct specialist.

Current session state:
- DTC count: {dtc_count}
- Active anomalies: {anomaly_count}
- Existing diagnoses: {diagnosis_count}
- Selected part: {selected_part}
- Active repair step: {active_repair_step}

Available intents:
- scan         — technician wants to scan the vehicle for DTCs or live PIDs
- diagnostic   — root-cause analysis of DTCs or symptoms (why is X happening)
- troubleshoot — step-by-step repair instructions for a known problem
- sensor       — inspect live sensor readings, gauges, or anomalies
- knowledge    — factual lookup: torque specs, part numbers, manuals, diagrams
- end          — conversation is finished (greetings, goodbyes, thanks)

Technician message:
"{user_message}"

Respond with ONLY the intent word, lowercase, no punctuation, no explanation.
Intent:"""


class SupervisorAgent(AgentInterface):
    """LLM-based intent classifier and router."""

    name = "supervisor"

    async def execute(self, state: DiagnosticState) -> DiagnosticState:
        start = time.time()
        user_message = _last_user_message(state)
        summary = _state_summary(state)
        prompt = SUPERVISOR_PROMPT.format(user_message=user_message, **summary)

        raw_text = ""
        llm_error: str | None = None
        if self.llm is None:
            intent = DEFAULT_INTENT
            llm_error = "no llm configured"
        else:
            try:
                response = await self.llm.complete(
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=10,
                    temperature=0.0,
                )
                raw_text = getattr(response, "text", "") or ""
                if getattr(response, "is_error", False):
                    llm_error = getattr(response, "error", "llm error")
                    intent = DEFAULT_INTENT
                else:
                    intent = _parse_intent(raw_text)
            except Exception as exc:  # noqa: BLE001 — supervisor must never crash the graph
                llm_error = f"{type(exc).__name__}: {exc}"
                logger.warning("supervisor llm call failed: %s", llm_error)
                intent = DEFAULT_INTENT

        next_agent = _normalize_to_state(intent)
        state["next_agent"] = next_agent  # type: ignore[typeddict-item]

        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "route",
                "inputs": {
                    "user_message": user_message[:200],
                    "state_summary": summary,
                },
                "outputs": {
                    "intent": intent,
                    "next_agent": next_agent,
                    "llm_raw": raw_text[:50],
                    "error": llm_error,
                },
            }
        )
        logger.info(
            "supervisor routed user_msg=%r → intent=%s next_agent=%s",
            user_message[:60],
            intent,
            next_agent,
        )
        return state


# ── helpers ──────────────────────────────────────────────────────────


def _last_user_message(state: DiagnosticState) -> str:
    """Return the content of the most recent user-role message, or ''."""
    for msg in reversed(state.get("messages", []) or []):
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "user":
            content = msg.get("content", "")
            return content if isinstance(content, str) else str(content)
    return ""


def _state_summary(state: DiagnosticState) -> dict[str, Any]:
    """Compact counts used in the supervisor prompt."""
    repair_steps = state.get("repair_steps") or []
    active_step: int | None = None
    if repair_steps:
        last = repair_steps[-1]
        if isinstance(last, dict):
            active_step = last.get("step_number")
    return {
        "dtc_count": len(state.get("dtc_codes") or []),
        "anomaly_count": len(state.get("anomaly_flags") or []),
        "diagnosis_count": len(state.get("diagnoses") or []),
        "selected_part": state.get("selected_part_uid") or "none",
        "active_repair_step": active_step if active_step is not None else "none",
    }


def _parse_intent(text: str) -> str:
    """Map an LLM response to one of :data:`VALID_INTENTS`.

    Tolerant of stray punctuation, leading whitespace, and explanations —
    we take the first alphabetic word and check membership. Anything else
    falls back to :data:`DEFAULT_INTENT`.
    """
    if not text:
        return DEFAULT_INTENT
    for token in re.findall(r"[a-z]+", text.lower()):
        if token in VALID_INTENTS:
            return token
    return DEFAULT_INTENT


def _normalize_to_state(intent: str) -> str:
    """Convert a parsed intent into a value safe for ``state['next_agent']``.

    ``end`` becomes the uppercase ``NextAgent`` literal ``"END"`` so the
    StateGraph route function in :mod:`backend.core.engine` can terminate.
    """
    if intent == "end":
        return "END"
    return intent
