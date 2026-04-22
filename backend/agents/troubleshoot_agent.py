"""Troubleshoot agent — generates step-by-step repair guidance.

Given the top diagnosis from ``state['diagnoses']``, the troubleshoot agent:

1. Looks up the target's **disassembly sequence** via
   :class:`backend.agents.tools.repair_planner.RepairPlanner`.
2. Retrieves the matching **OEM procedure** from the manual corpus via
   :class:`backend.agents.tools.rag_retriever.RagRetriever`.
3. Calls the LLM to fuse (sequence + manual + diagnosis context) into a
   cleaned list of ordered steps.
4. Writes the final steps to ``state['repair_steps']`` and emits one set
   of 3D bridge commands **per step**:
   - ``highlight_parts`` — the parts touched by the current step.
   - ``explode_to_part`` — disassembly progress up to step N.
   - ``focus_part`` — camera fly-to the primary part.
5. Routes back to the supervisor with ``next_agent='END'`` (LangGraph's
   terminal marker — the engine ends the hop chain).

The ``record_step_outcome`` helper lets the WebSocket bridge report
technician feedback ("pass" / "fail" / "skip") back into the state so the
next run of the ACE loop can learn from corrections.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

from backend.core.interfaces.agent_interface import AgentInterface
from backend.core.state import DiagnosticState

logger = logging.getLogger("autodiag.agents.troubleshoot")


MAX_STEPS = 12
DEFAULT_STEP_MINUTES = 5


def _rag_disabled() -> bool:
    return (os.getenv("AUTODIAG_DISABLE_RAG", "0").strip().lower() in {"1", "true", "yes", "on"})


TROUBLESHOOT_PROMPT = """You are the repair specialist for an automotive AI.
Given a confirmed diagnosis, a factory disassembly sequence, and relevant
service-manual excerpts, produce a clean ordered list of repair steps.

## Vehicle
{make} {model} {year} — profile: {vehicle_profile_id}

## Diagnosis
- Cause: {cause}
- Confidence: {confidence}
- Severity: {severity}
- Recommended action: {recommended_action}
- Affected part(s): {affected_parts}

## Factory disassembly sequence ({sequence_source})
{sequence_block}

## Manual excerpts
{manual_block}

## Task
Return ONLY a JSON object with this exact shape:

{{
  "steps": [
    {{
      "instruction": "one short imperative sentence",
      "tools": ["10mm socket", "torque wrench (5-50 Nm)"],
      "torque_nm": 25,
      "warning": "Engine must be cold.",
      "estimated_minutes": 3,
      "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
      "3d_action": "highlight" | "explode" | "focus"
    }}
  ]
}}

Rules:
- Order matches physical disassembly (cover first, plug last).
- Keep at most {max_steps} steps.
- Every step must list the part_uids it touches.
- Use "explode" for removal steps, "focus" for inspection, "highlight" otherwise.
- Never invent torque values — only use values from the sources above.
"""


class TroubleshootAgent(AgentInterface):
    """Generate and stage a step-by-step repair plan for the top diagnosis."""

    name = "troubleshoot"

    def __init__(
        self,
        llm: Any | None = None,
        tools: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(llm=llm, tools=tools)

    async def execute(self, state: DiagnosticState) -> DiagnosticState:
        start = time.time()

        diagnosis = _primary_diagnosis(state)
        if not diagnosis:
            return self._finalize_no_diagnosis(state, start)

        target_part = _target_part(diagnosis, state)
        profile_id = state.get("vehicle_profile_id") or ""

        # ── 1. Repair planner lookup ────────────────────────────────
        plan = self._lookup_plan(target_part, profile_id)

        # ── 2. Manual search for OEM context ────────────────────────
        manual_hits = self._search_manual(diagnosis, profile_id)

        # ── 3. LLM fusion ───────────────────────────────────────────
        raw_text, llm_error = await self._call_llm(
            state=state,
            diagnosis=diagnosis,
            plan=plan,
            manual_hits=manual_hits,
        )
        steps = self._parse_steps(raw_text)

        # ── 4. Fallback: synthesize from sequence/manual directly ──
        if not steps:
            steps = _synthesize_from_plan(plan, manual_hits, diagnosis)

        steps = _normalize_steps(steps)

        state["repair_steps"] = steps
        if steps:
            self.queue_step_commands(state, steps[0])

        state["next_agent"] = "END"
        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "plan_repair",
                "inputs": {
                    "diagnosis_id": diagnosis.get("id"),
                    "target_part_uid": target_part,
                    "vehicle_profile_id": profile_id,
                },
                "outputs": {
                    "step_count": len(steps),
                    "plan_match_type": plan.get("match_type") if plan.get("ok") else None,
                    "plan_source": "sequence" if plan.get("ok") else "llm_generic",
                    "manual_hits": len(manual_hits),
                    "llm_error": llm_error,
                    "next_agent": "END",
                },
            }
        )
        logger.info(
            "troubleshoot steps=%d source=%s target=%s",
            len(steps),
            "sequence" if plan.get("ok") else "generic",
            target_part,
        )
        return state

    # ── step feedback ────────────────────────────────────────────────

    @staticmethod
    def record_step_outcome(
        state: DiagnosticState,
        step_index: int,
        outcome: str,
        details: str | None = None,
    ) -> DiagnosticState:
        """Record technician feedback on a repair step.

        Called by the WebSocket bridge when the client sends
        ``step_outcome`` with ``outcome='pass'|'fail'|'skip'``. Updates the
        step in place and appends a feedback entry if the outcome is
        ``fail`` (correction) or ``skip`` (logged reason).
        """
        outcome = (outcome or "").lower().strip()
        if outcome not in {"pass", "fail", "skip"}:
            raise ValueError(f"invalid step outcome: {outcome!r}")

        steps = state.get("repair_steps") or []
        step = next((s for s in steps if s.get("index") == step_index), None)
        if step is None:
            raise ValueError(f"step {step_index} not found in repair_steps")

        step["outcome"] = outcome
        if details:
            step["outcome_details"] = details

        if outcome == "fail":
            diag = _primary_diagnosis(state)
            state.setdefault("feedback_history", []).append(
                {
                    "diagnosis_id": (diag or {}).get("id", "unknown"),
                    "rating": 1,
                    "correction": (
                        f"step {step_index} failed: {details or 'no details'}"
                    ),
                    "timestamp": time.time(),
                    "step_index": step_index,
                }
            )
        elif outcome == "skip" and details:
            state.setdefault("feedback_history", []).append(
                {
                    "diagnosis_id": (_primary_diagnosis(state) or {}).get(
                        "id", "unknown"
                    ),
                    "rating": 3,
                    "correction": f"step {step_index} skipped: {details}",
                    "timestamp": time.time(),
                    "step_index": step_index,
                }
            )

        state.setdefault("audit_log", []).append(
            {
                "timestamp": time.time(),
                "agent": "troubleshoot",
                "action": "record_step_outcome",
                "inputs": {
                    "step_index": step_index,
                    "outcome": outcome,
                    "details": details,
                },
                "outputs": {
                    "feedback_recorded": outcome in {"fail", "skip"} and bool(
                        details or outcome == "fail"
                    ),
                },
            }
        )
        return state

    # ── pipeline helpers ─────────────────────────────────────────────

    def _lookup_plan(self, part_uid: str, profile_id: str) -> dict[str, Any]:
        planner = self.tools.get("repair_planner")
        if planner is None or not part_uid or not profile_id:
            return {"ok": False, "reason": "planner unavailable"}
        try:
            return planner.plan(part_uid, profile_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("repair_planner failed: %s", exc)
            return {"ok": False, "reason": f"planner error: {exc}"}

    def _search_manual(
        self, diagnosis: dict[str, Any], profile_id: str
    ) -> list[dict[str, Any]]:
        if _rag_disabled():
            logger.info("troubleshoot.rag bypass enabled — skipping manual retrieval")
            return []
        retriever = self.tools.get("rag_retriever")
        if retriever is None or not profile_id:
            return []
        query = diagnosis.get("recommended_action") or diagnosis.get("cause") or ""
        if not query:
            return []
        try:
            return list(retriever.search_manual(query, profile_id, top_k=5))
        except Exception as exc:  # noqa: BLE001
            logger.warning("rag_retriever failed: %s", exc)
            return []

    async def _call_llm(
        self,
        *,
        state: DiagnosticState,
        diagnosis: dict[str, Any],
        plan: dict[str, Any],
        manual_hits: list[dict[str, Any]],
    ) -> tuple[str, str | None]:
        if self.llm is None:
            return "", "no llm configured"
        prompt = TROUBLESHOOT_PROMPT.format(
            make=state.get("make", "unknown"),
            model=state.get("model", "unknown"),
            year=state.get("year", "unknown"),
            vehicle_profile_id=state.get("vehicle_profile_id", "unknown"),
            cause=diagnosis.get("cause", ""),
            confidence=round(float(diagnosis.get("confidence", 0.0)), 2),
            severity=diagnosis.get("severity", "warning"),
            recommended_action=diagnosis.get("recommended_action", ""),
            affected_parts=", ".join(diagnosis.get("affected_part_uids") or []),
            sequence_source=plan.get("match_type") if plan.get("ok") else "none",
            sequence_block=_format_sequence_block(plan),
            manual_block=_format_manual_block(manual_hits),
            max_steps=MAX_STEPS,
        )
        try:
            response = await self.llm.complete(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=1200,
                temperature=0.1,
                response_format={"type": "json_object"},
            )
            text = getattr(response, "text", "") or ""
            if getattr(response, "is_error", False):
                return text, getattr(response, "error", "llm error")
            return text, None
        except Exception as exc:  # noqa: BLE001
            logger.warning("troubleshoot llm call failed: %s", exc)
            return "", f"{type(exc).__name__}: {exc}"

    def _parse_steps(self, raw_text: str) -> list[dict[str, Any]]:
        if not raw_text.strip():
            return []
        payload = _extract_json_object(raw_text)
        if not payload:
            return []
        items = payload.get("steps")
        if not isinstance(items, list):
            return []
        out: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            out.append(
                {
                    "instruction": str(item.get("instruction", "")).strip()[:400],
                    "tools": [str(t) for t in (item.get("tools") or [])],
                    "torque_nm": _as_float_or_none(item.get("torque_nm")),
                    "warning": (
                        str(item["warning"]).strip()
                        if item.get("warning") not in (None, "")
                        else None
                    ),
                    "estimated_minutes": int(
                        item.get("estimated_minutes") or DEFAULT_STEP_MINUTES
                    ),
                    "part_uids": [str(p) for p in (item.get("part_uids") or [])],
                    "3d_action": str(item.get("3d_action", "highlight")).lower(),
                }
            )
        return out

    @staticmethod
    def queue_step_commands(state: DiagnosticState, step: dict[str, Any]) -> None:
        commands = state.setdefault("pending_commands", [])  # type: ignore[typeddict-item]
        part_uids = list(step.get("part_uids") or [])
        if not part_uids:
            return
        index = int(step.get("index") or 0)

        commands.append(
            {
                "method": "explode_to_part",
                "params": {
                    "target_part_uid": part_uids[0],
                    "up_to_step": index,
                },
            }
        )
        commands.append(
            {
                "method": "highlight_parts",
                "params": {
                    "part_uids": part_uids,
                    "severity": "high",
                    "pulse_speed": 2.5,
                    "step_index": index,
                },
            }
        )
        commands.append(
            {
                "method": "focus_part",
                "params": {
                    "part_uid": part_uids[0],
                    "zoom_level": 0.6,
                    "animate": True,
                },
            }
        )

    def _finalize_no_diagnosis(
        self, state: DiagnosticState, start: float
    ) -> DiagnosticState:
        # Route to diagnostic if DTCs are present (need analysis first).
        # Route to END if there is nothing to work with at all.
        # Never return to supervisor: it would re-fire the rule-based pre-filter
        # and immediately re-route back here, creating an infinite loop.
        dtcs = state.get("dtc_codes") or []
        next_agent = "diagnostic" if dtcs else "END"
        state["next_agent"] = next_agent
        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "plan_repair",
                "inputs": {},
                "outputs": {
                    "step_count": 0,
                    "next_agent": next_agent,
                    "note": "no diagnosis available — routing to diagnostic" if dtcs else "no diagnosis available — terminating",
                },
            }
        )
        return state


# ── pure helpers ─────────────────────────────────────────────────────


def _primary_diagnosis(state: DiagnosticState) -> dict[str, Any] | None:
    diagnoses = state.get("diagnoses") or []
    return diagnoses[0] if diagnoses else None


def _target_part(diagnosis: dict[str, Any], state: DiagnosticState) -> str:
    """Pick the part_uid the technician is actually going to service."""
    selected = state.get("selected_part_uid")
    if selected:
        return selected
    affected = diagnosis.get("affected_part_uids") or []
    if affected:
        return str(affected[0])
    root = diagnosis.get("root_cause_part_uid")
    return str(root) if root else ""


def _normalize_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Stamp a 1-based index and clamp to ``MAX_STEPS``."""
    clean: list[dict[str, Any]] = []
    for i, step in enumerate(steps[:MAX_STEPS], start=1):
        step = dict(step)
        step["index"] = i
        step.setdefault("outcome", None)
        clean.append(step)
    return clean


def _synthesize_from_plan(
    plan: dict[str, Any],
    manual_hits: list[dict[str, Any]],
    diagnosis: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build steps directly from the disassembly JSON when the LLM is silent."""
    if plan.get("ok"):
        raw_steps = plan.get("steps") or []
        return [
            {
                "instruction": s.get("instruction", ""),
                "tools": list(s.get("tools") or []),
                "torque_nm": s.get("torque_nm"),
                "warning": s.get("warning"),
                "estimated_minutes": int(plan.get("estimated_minutes") or 10)
                // max(1, len(raw_steps)),
                "part_uids": list(s.get("part_uids") or []),
                "3d_action": "explode" if s.get("part_uids") else "highlight",
            }
            for s in raw_steps
        ]

    # Generic fallback — one step per manual hit, plus a closing verification.
    generic: list[dict[str, Any]] = [
        {
            "instruction": (
                diagnosis.get("recommended_action")
                or f"Inspect {', '.join(diagnosis.get('affected_part_uids') or []) or 'the affected component'}."
            ),
            "tools": [],
            "torque_nm": None,
            "warning": "No factory disassembly sequence available. Follow OEM manual steps carefully.",
            "estimated_minutes": 10,
            "part_uids": list(diagnosis.get("affected_part_uids") or []),
            "3d_action": "focus",
        }
    ]
    for hit in manual_hits[:3]:
        generic.append(
            {
                "instruction": (hit.get("text") or "")[:300],
                "tools": [],
                "torque_nm": None,
                "warning": None,
                "estimated_minutes": 5,
                "part_uids": list(diagnosis.get("affected_part_uids") or []),
                "3d_action": "highlight",
            }
        )
    generic.append(
        {
            "instruction": "Clear the fault codes and verify the repair with a short road test.",
            "tools": ["scan tool"],
            "torque_nm": None,
            "warning": "Re-scan after 5 minutes of driving to confirm no pending codes.",
            "estimated_minutes": 10,
            "part_uids": list(diagnosis.get("affected_part_uids") or []),
            "3d_action": "focus",
        }
    )
    return generic


def _format_sequence_block(plan: dict[str, Any]) -> str:
    if not plan.get("ok"):
        return f"(no factory sequence: {plan.get('reason', 'unknown')})"
    lines = [
        f"Title: {plan.get('title')}",
        f"Estimated minutes: {plan.get('estimated_minutes')}",
        f"Required tools: {', '.join(plan.get('required_tools') or []) or '(none)'}",
        "Steps:",
    ]
    for step in plan.get("steps") or []:
        idx = step.get("index")
        lines.append(f"  {idx}. {step.get('instruction', '')}")
        parts = step.get("part_uids") or []
        if parts:
            lines.append(f"      parts: {', '.join(parts)}")
        if step.get("torque_nm"):
            lines.append(f"      torque: {step['torque_nm']} Nm")
        if step.get("warning"):
            lines.append(f"      warning: {step['warning']}")
    return "\n".join(lines)


def _format_manual_block(hits: list[dict[str, Any]]) -> str:
    if not hits:
        return "(no manual hits)"
    lines: list[str] = []
    for hit in hits[:5]:
        lines.append(
            f"- {hit.get('source', '?')} p.{hit.get('page', '?')}: "
            f"{hit.get('text', '')[:250]}"
        )
    return "\n".join(lines)


def _as_float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def _extract_json_object(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    match = _JSON_FENCE_RE.search(text)
    if match:
        try:
            parsed = json.loads(match.group(1))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        try:
            parsed = json.loads(text[first : last + 1])
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None
