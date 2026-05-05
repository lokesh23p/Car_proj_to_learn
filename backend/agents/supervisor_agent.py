"""Supervisor agent — classifies the technician's intent and routes to a specialist.

The supervisor is the entry node of the LangGraph engine. It performs a
single short LLM call to map the most recent user message onto one of six
intents (``scan``, ``diagnostic``, ``troubleshoot``, ``sensor``,
``knowledge``, ``rul``, ``end``) and writes the result to ``state['next_agent']``.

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

# DTC code pattern: P/B/C/U followed by 4 digits (e.g. P0301, U0100)
_DTC_RE = re.compile(r"\b[PBCU]\d{4}\b", re.IGNORECASE)

# Action words that signal a repair/troubleshoot intent
_TROUBLESHOOT_ACTIONS = frozenset({
    "fix", "repair", "replace", "steps", "step", "procedure",
    "how to fix", "walk me through", "troubleshoot", "troubleshooting",
    "guide", "diagnose", "resolve", "what do i do",
})


VALID_INTENTS: frozenset[str] = frozenset(
    {"scan", "diagnostic", "troubleshoot", "sensor", "knowledge", "rul", "end"}
)
DEFAULT_INTENT = "knowledge"
_PRESEEDED_INTENTS: frozenset[str] = frozenset(
    {"scan", "diagnostic", "troubleshoot", "sensor", "knowledge", "rul"}
)

_RUL_TERMS = frozenset(
    {
        "rul",
        "remaining useful life",
        "useful life",
        "remaining life",
        "health forecast",
        "battery health",
        "component health",
        "subsystem health",
        "service forecast",
        "predictive maintenance",
    }
)


def _state_based_intent(state: DiagnosticState) -> str:
    """Rule-based fallback intent when the LLM is unavailable or fails.

    Drives the pipeline forward deterministically so dev environments without
    a configured LLM still produce useful output instead of the knowledge
    agent's "I couldn't find this" fallback every time.
    """
    dtcs = state.get("dtc_codes") or []
    diagnoses = state.get("diagnoses") or []
    if dtcs and not diagnoses:
        return "diagnostic"
    if diagnoses:
        return "troubleshoot"
    return DEFAULT_INTENT


SUPERVISOR_PROMPT = """You are the supervisor for an automotive diagnostic AI.
Your only job is to classify the technician's latest message and route it to
the correct specialist.

Current session state:
- DTC count: {dtc_count}
- Active anomalies: {anomaly_count}
- Existing diagnoses: {diagnosis_count}
- Selected part: {selected_part}
- Active repair step: {active_repair_step}

Available intents — read carefully, the boundaries matter:
- scan         — technician explicitly wants to scan the vehicle for DTCs or live PIDs
                 (e.g. "scan the car", "read fault codes", "check live data")
- diagnostic   — root-cause analysis: WHY is a fault happening, what caused it
                 (e.g. "why is P0301 firing", "what caused this misfire")
- troubleshoot — HOW to fix a fault: step-by-step repair procedure or walk-through
                 (e.g. "how do I fix P0171", "steps to replace spark plug",
                  "walk me through this repair", "show me the repair procedure")
- sensor       — inspect, graph, or explain live sensor readings or anomalies
                 (e.g. "show RPM", "why is coolant temp high", "check fuel trim")
- rul          — component health / Remaining Useful Life / predictive maintenance
                 forecasts from existing sensor history
                 (e.g. "battery health", "show RUL", "remaining useful life")
- knowledge    — general automotive question, open-ended diagnostic help,
                 explanation of symptoms or systems, or anything that doesn't
                 fit the other categories; also used when manual lookup is
                 not applicable (e.g. "what causes P0171", "is 95°C coolant temp
                  normal", "spark plug torque spec", "wiring diagram for MAF sensor")
- end          — conversation is finished: greetings, goodbyes, thanks, small talk

Key distinction — troubleshoot vs knowledge:
- "show me the steps to fix P0171" → troubleshoot  (action: repair procedure)
- "what causes P0171" → diagnostic  (action: root cause)
- "what is the torque for spark plugs" → knowledge  (action: look up a spec)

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

        # Bridge handlers can pre-seed next_agent to deterministically jump
        # into a specialist on the first hop.
        preseeded = str(state.get("next_agent") or "").strip().lower()

        # Rule-based pre-filter: catches high-confidence cases (DTC + action/causal
        # words) without spending an LLM call, and avoids known misclassifications.
        rule_intent = _rule_based_intent(user_message)

        if preseeded in _PRESEEDED_INTENTS:
            intent = preseeded
            logger.info("supervisor honored pre-seeded route: %s", preseeded)
        elif rule_intent is not None:
            intent = rule_intent
            logger.info("supervisor pre-filter matched intent=%s", intent)
        elif self.llm is None:
            intent = _state_based_intent(state)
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
                    intent = _state_based_intent(state)
                else:
                    intent = _parse_intent(raw_text)
            except Exception as exc:  # noqa: BLE001 — supervisor must never crash the graph
                llm_error = f"{type(exc).__name__}: {exc}"
                logger.warning("supervisor llm call failed: %s", llm_error)
                intent = _state_based_intent(state)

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


def _rule_based_intent(message: str) -> str | None:
    """Fast rule-based pre-filter — returns an intent or None (defer to LLM).

    Catches the highest-confidence cases so the LLM doesn't misclassify them:
    - A DTC code + repair action word → ``troubleshoot``
    - A DTC code + causal question word → ``diagnostic``

    Returns ``None`` for everything else so the LLM handles it.
    """
    low = message.lower()
    has_dtc = bool(_DTC_RE.search(message))

    if has_dtc:
        # Any action word alongside a DTC → troubleshoot
        if any(action in low for action in _TROUBLESHOOT_ACTIONS):
            return "troubleshoot"
        # Causal question words alongside a DTC → diagnostic
        if any(w in low for w in ("why", "what cause", "what caused", "root cause")):
            return "diagnostic"

    if any(term in low for term in _RUL_TERMS):
        return "rul"

    return None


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
