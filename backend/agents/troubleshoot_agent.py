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

from datetime import UTC, datetime, timedelta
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
MAX_RUNTIME_REPAIRS = 2


def _rag_disabled() -> bool:
    return (os.getenv("AUTODIAG_DISABLE_RAG", "0").strip().lower() in {"1", "true", "yes", "on"})


def _runtime_troubleshoot_enabled() -> bool:
    return (
        os.getenv("AUTODIAG_RUNTIME_TROUBLESHOOT", "0").strip().lower()
        in {"1", "true", "yes", "on"}
    )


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

## Safety warnings
{safety_block}

## Factory disassembly sequence ({sequence_source})
{sequence_block}

## Manual excerpts
{manual_block}

## Telemetry context
{telemetry_block}

## Task
If safety warnings are present above, the FIRST step(s) in your repair procedure
MUST address those safety concerns before any mechanical work begins.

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
- Use telemetry only for safety warnings and verification steps; do not reorder
  or replace factory disassembly steps based on telemetry.
- If telemetry shows active high/critical anomalies, include a final scan or
  live-data verification step for the affected PID(s).
"""

RUNTIME_TROUBLESHOOT_PROMPT = """You are the troubleshooting planner for an automotive AI.
Generate an ordered runtime repair plan.

Vehicle profile: {vehicle_profile_id}
Diagnosis cause: {cause}
Recommended action: {recommended_action}
Candidate parts (ranked): {candidate_parts}

Telemetry context:
{telemetry_block}

Return ONLY JSON:
{{
  "steps": [
    {{
      "instruction": "short imperative step",
      "tools": ["optional tool"],
      "torque_nm": 25,
      "warning": "optional warning",
      "estimated_minutes": 4,
      "part_uids": ["PART.UID.EXAMPLE"],
      "3d_action": "highlight" | "focus" | "explode"
    }}
  ]
}}

Rules:
- Maximum {max_steps} steps.
- Each step must include at least one part_uid from candidate parts.
- Use "explode" for removal/disassembly actions only.
- Keep language concise and procedural.
- Use telemetry only for safety warnings and final verification; do not reorder
  or replace the candidate-part repair flow based on telemetry.
"""

RUNTIME_TROUBLESHOOT_REPAIR_PROMPT = """Fix this runtime repair plan so all steps are valid.
Candidate parts: {candidate_parts}
Validation issues:
{issues}

Current steps JSON:
{draft_steps}

Return ONLY JSON with the same shape:
{{"steps":[{{"instruction":"","tools":[],"torque_nm":null,"warning":null,"estimated_minutes":5,"part_uids":[],"3d_action":"highlight"}}]}}
"""

REPAIR_REPLAN_PROMPT = """A technician reported a problem during an active repair workflow.

Vehicle profile: {vehicle_profile_id}
Issue type: {issue_type}
Problem details: {details}

Diagnosis:
{diagnosis_json}

Failed step:
{failed_step_json}

Completed steps:
{completed_steps_json}

Remaining original steps:
{remaining_steps_json}

Telemetry:
{telemetry_block}

Manual context:
{manual_block}

Create recovery-focused steps that start immediately after the failed step.
Keep the current diagnosis unless the details explicitly prove it is wrong.
Include a recovery step first, then any remaining safe continuation steps.
Return at most {max_steps} steps. Each step must include at least one part_uid.

Return ONLY JSON with the same shape:
{{"steps":[{{"instruction":"","tools":[],"torque_nm":null,"warning":null,"estimated_minutes":5,"part_uids":[],"3d_action":"highlight"}}]}}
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
        if _runtime_troubleshoot_enabled():
            return await self._execute_runtime(state)
        return await self._execute_legacy(state)

    async def _execute_legacy(self, state: DiagnosticState) -> DiagnosticState:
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
        telemetry_block = _format_telemetry_context(state)

        # ── 3. LLM fusion ───────────────────────────────────────────
        raw_text, llm_error = await self._call_llm(
            state=state,
            diagnosis=diagnosis,
            plan=plan,
            manual_hits=manual_hits,
            telemetry_block=telemetry_block,
        )
        steps = self._parse_steps(raw_text)

        # ── 4. Fallback: synthesize from sequence/manual directly ──
        if not steps:
            steps = _synthesize_from_plan(
                plan,
                manual_hits,
                diagnosis,
                state=state,
            )

        steps = _normalize_steps(steps)
        steps = _prepend_safety_step(self, state, diagnosis, steps)

        state["repair_steps"] = steps
        first_real = next((s for s in steps if not s.get("is_safety_step")), None)
        if first_real:
            self.queue_step_commands(state, first_real)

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

    async def _execute_runtime(self, state: DiagnosticState) -> DiagnosticState:
        start = time.time()
        diagnosis = _primary_diagnosis(state)
        if not diagnosis:
            return self._finalize_no_diagnosis(state, start)

        profile_id = state.get("vehicle_profile_id") or ""
        context = self._build_runtime_context(state, diagnosis, profile_id)
        context["telemetry_block"] = _format_telemetry_context(state)

        raw_text, llm_error = await self._call_runtime_llm(
            diagnosis=diagnosis,
            profile_id=profile_id,
            context=context,
        )
        steps = self._parse_steps(raw_text)
        steps, issues = self._validate_and_enrich_runtime_steps(steps, profile_id)

        repairs = 0
        while issues and repairs < MAX_RUNTIME_REPAIRS:
            repairs += 1
            repaired_text, repair_error = await self._call_runtime_llm_repair(
                context=context,
                issues=issues,
                draft_steps=steps,
            )
            if repair_error and llm_error is None:
                llm_error = repair_error
            repaired_steps = self._parse_steps(repaired_text)
            if not repaired_steps:
                break
            steps, issues = self._validate_and_enrich_runtime_steps(
                repaired_steps,
                profile_id,
            )

        if not steps:
            logger.warning(
                "troubleshoot fallback triggered: llm_error=%r raw_len=%d issues=%s",
                llm_error, len(raw_text), issues,
            )
            steps = _synthesize_runtime_fallback(diagnosis, context, state=state)
            steps, issues = self._validate_and_enrich_runtime_steps(steps, profile_id)

        steps = _normalize_steps(steps)
        steps = _prepend_safety_step(self, state, diagnosis, steps)

        state["repair_steps"] = steps
        first_real = next((s for s in steps if not s.get("is_safety_step")), None)
        if first_real:
            self.queue_step_commands(state, first_real)
        state["next_agent"] = "END"
        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "plan_repair_runtime",
                "inputs": {
                    "diagnosis_id": diagnosis.get("id"),
                    "vehicle_profile_id": profile_id,
                },
                "outputs": {
                    "step_count": len(steps),
                    "candidate_count": len(context.get("candidates") or []),
                    "validation_issues": issues[:10],
                    "llm_error": llm_error,
                    "repair_attempts": repairs,
                    "next_agent": "END",
                },
            }
        )
        logger.info(
            "troubleshoot runtime steps=%d candidates=%d issues=%d",
            len(steps),
            len(context.get("candidates") or []),
            len(issues),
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

    async def replan_after_step_failure(
        self,
        state: DiagnosticState,
        *,
        step_index: int,
        details: str | None,
    ) -> dict[str, Any]:
        """Revise the active repair workflow after a technician reports a problem."""
        start = time.time()
        issue_type = classify_repair_problem(details or "")
        steps = list(state.get("repair_steps") or [])
        failed_step = next((s for s in steps if int(s.get("index") or 0) == step_index), None)
        diagnosis = _primary_diagnosis(state) or {}

        if failed_step is None:
            return {
                "status": "needs_human_review",
                "issue_type": issue_type,
                "message": f"Step {step_index} is no longer available for replanning.",
                "step_count": len(steps),
            }

        if issue_type == "possible_wrong_diagnosis":
            self._record_replan_attempt(
                state,
                start=start,
                step_index=step_index,
                issue_type=issue_type,
                details=details,
                status="needs_human_review",
                step_count=len(steps),
                llm_error=None,
            )
            return {
                "status": "needs_human_review",
                "issue_type": issue_type,
                "message": (
                    "The reported problem suggests the active diagnosis may be wrong. "
                    "Pause this workflow and review the diagnosis before continuing."
                ),
                "step_count": len(steps),
            }

        completed = [dict(s) for s in steps if int(s.get("index") or 0) < step_index]
        remaining = [dict(s) for s in steps if int(s.get("index") or 0) > step_index]
        blocked_failed = dict(failed_step)
        blocked_failed["outcome"] = "fail"
        blocked_failed["blocked"] = True
        if details:
            blocked_failed["outcome_details"] = details
        blocked_failed["replan_reason"] = issue_type

        profile_id = str(state.get("vehicle_profile_id") or "")
        raw_text, llm_error = await self._call_replan_llm(
            state=state,
            diagnosis=diagnosis,
            failed_step=blocked_failed,
            completed_steps=completed,
            remaining_steps=remaining,
            issue_type=issue_type,
            details=details or "",
            profile_id=profile_id,
        )
        recovery_steps = self._parse_steps(raw_text)
        recovery_steps, validation_issues = self._validate_and_enrich_runtime_steps(
            recovery_steps,
            profile_id,
        )
        if not recovery_steps:
            recovery_steps = _synthesize_recovery_steps(
                issue_type=issue_type,
                details=details or "",
                failed_step=blocked_failed,
                remaining_steps=remaining,
            )
            recovery_steps, validation_issues = self._validate_and_enrich_runtime_steps(
                recovery_steps,
                profile_id,
            )

        if not recovery_steps:
            self._record_replan_attempt(
                state,
                start=start,
                step_index=step_index,
                issue_type=issue_type,
                details=details,
                status="needs_human_review",
                step_count=len(steps),
                llm_error=llm_error,
            )
            return {
                "status": "needs_human_review",
                "issue_type": issue_type,
                "message": "I could not produce a safe revised workflow. Pause for human review.",
                "step_count": len(steps),
                "validation_issues": validation_issues[:10],
            }

        annotated_recovery: list[dict[str, Any]] = []
        for step in recovery_steps:
            item = dict(step)
            item["replanned_from_step"] = step_index
            item["replan_reason"] = issue_type
            item["outcome"] = None
            annotated_recovery.append(item)

        combined = _normalize_steps([*completed, blocked_failed, *annotated_recovery])
        state["repair_steps"] = combined
        first_recovery = next(
            (s for s in combined if int(s.get("replanned_from_step") or 0) == step_index),
            None,
        )
        if first_recovery:
            self.queue_step_commands(state, first_recovery)

        self._record_replan_attempt(
            state,
            start=start,
            step_index=step_index,
            issue_type=issue_type,
            details=details,
            status="updated_workflow",
            step_count=len(combined),
            llm_error=llm_error,
        )
        return {
            "status": "updated_workflow",
            "issue_type": issue_type,
            "message": (
                f"Replanned the repair from step {step_index} for a "
                f"{issue_type.replace('_', ' ')}."
            ),
            "step_count": len(combined),
            "validation_issues": validation_issues[:10],
        }

    async def _call_replan_llm(
        self,
        *,
        state: DiagnosticState,
        diagnosis: dict[str, Any],
        failed_step: dict[str, Any],
        completed_steps: list[dict[str, Any]],
        remaining_steps: list[dict[str, Any]],
        issue_type: str,
        details: str,
        profile_id: str,
    ) -> tuple[str, str | None]:
        if self.llm is None:
            return "", "no llm configured"
        manual_hits = self._lookup_replan_manual_context(
            profile_id=profile_id,
            issue_type=issue_type,
            details=details,
            failed_step=failed_step,
        )
        prompt = REPAIR_REPLAN_PROMPT.format(
            vehicle_profile_id=profile_id or "unknown",
            issue_type=issue_type,
            details=details or "no details provided",
            diagnosis_json=json.dumps(diagnosis, ensure_ascii=True, default=str),
            failed_step_json=json.dumps(failed_step, ensure_ascii=True, default=str),
            completed_steps_json=json.dumps(completed_steps, ensure_ascii=True, default=str),
            remaining_steps_json=json.dumps(remaining_steps, ensure_ascii=True, default=str),
            telemetry_block=_format_telemetry_context(state),
            manual_block=_format_manual_hits(manual_hits),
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
            return "", f"{type(exc).__name__}: {exc}"

    def _lookup_replan_manual_context(
        self,
        *,
        profile_id: str,
        issue_type: str,
        details: str,
        failed_step: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if _rag_disabled():
            return []
        retriever = self.tools.get("rag_retriever")
        if retriever is None or not hasattr(retriever, "search_manual"):
            return []
        query = " ".join(
            [
                issue_type.replace("_", " "),
                details,
                str(failed_step.get("instruction") or ""),
            ]
        ).strip()
        if not query:
            return []
        try:
            return list(retriever.search_manual(query, profile_id, top_k=2))
        except Exception:  # noqa: BLE001
            return []

    def _record_replan_attempt(
        self,
        state: DiagnosticState,
        *,
        start: float,
        step_index: int,
        issue_type: str,
        details: str | None,
        status: str,
        step_count: int,
        llm_error: str | None,
    ) -> None:
        state.setdefault("repair_replans", []).append(  # type: ignore[typeddict-item]
            {
                "timestamp": start,
                "step_index": step_index,
                "issue_type": issue_type,
                "details": details,
                "status": status,
                "step_count": step_count,
                "llm_error": llm_error,
            }
        )
        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "replan_after_step_failure",
                "inputs": {
                    "step_index": step_index,
                    "issue_type": issue_type,
                    "details": details,
                },
                "outputs": {
                    "status": status,
                    "step_count": step_count,
                    "llm_error": llm_error,
                },
            }
        )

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
        telemetry_block: str,
    ) -> tuple[str, str | None]:
        if self.llm is None:
            return "", "no llm configured"
        safety_ctx = list(diagnosis.get("safety_context") or [])
        if safety_ctx:
            safety_block = "## SAFETY WARNINGS — Address these BEFORE starting any repair:\n" + "\n".join(
                f"- {w}" for w in safety_ctx
            )
        else:
            safety_block = "(none)"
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
            safety_block=safety_block,
            sequence_source=plan.get("match_type") if plan.get("ok") else "none",
            sequence_block=_format_sequence_block(plan),
            manual_block=_format_manual_block(manual_hits),
            telemetry_block=telemetry_block,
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

    async def _call_runtime_llm(
        self,
        *,
        diagnosis: dict[str, Any],
        profile_id: str,
        context: dict[str, Any],
    ) -> tuple[str, str | None]:
        if self.llm is None:
            return "", "no llm configured"
        prompt = RUNTIME_TROUBLESHOOT_PROMPT.format(
            vehicle_profile_id=profile_id or "unknown",
            cause=diagnosis.get("cause", ""),
            recommended_action=diagnosis.get("recommended_action", ""),
            candidate_parts=", ".join(context.get("candidates") or []),
            telemetry_block=context.get("telemetry_block") or "(none)",
            max_steps=MAX_STEPS,
        )
        try:
            response = await self.llm.complete(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=2000,
                # max_tokens=1200,
                temperature=0.1,
                response_format={"type": "json_object"},
            )
            text = getattr(response, "text", "") or ""
            if getattr(response, "is_error", False):
                return text, getattr(response, "error", "llm error")
            return text, None
        except Exception as exc:  # noqa: BLE001
            return "", f"{type(exc).__name__}: {exc}"

    async def _call_runtime_llm_repair(
        self,
        *,
        context: dict[str, Any],
        issues: list[str],
        draft_steps: list[dict[str, Any]],
    ) -> tuple[str, str | None]:
        if self.llm is None:
            return "", "no llm configured"
        prompt = RUNTIME_TROUBLESHOOT_REPAIR_PROMPT.format(
            candidate_parts=", ".join(context.get("candidates") or []),
            issues="\n".join(f"- {i}" for i in issues[:20]),
            draft_steps=json.dumps(draft_steps, ensure_ascii=True),
        )
        try:
            response = await self.llm.complete(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=1200,
                temperature=0.0,
                response_format={"type": "json_object"},
            )
            text = getattr(response, "text", "") or ""
            if getattr(response, "is_error", False):
                return text, getattr(response, "error", "llm error")
            return text, None
        except Exception as exc:  # noqa: BLE001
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
                    "motion": [
                        {
                            "part_uid": str(m.get("part_uid", "")),
                            "removal_axis": list(m.get("removal_axis") or [0.0, 1.0, 0.0]),
                            "explosion_distance": _as_float_or_none(m.get("explosion_distance")) or 0.0,
                        }
                        for m in (item.get("motion") or [])
                        if isinstance(m, dict)
                    ],
                }
            )
        return out

    def queue_step_commands(self, state: DiagnosticState, step: dict[str, Any]) -> None:
        commands = state.setdefault("pending_commands", [])  # type: ignore[typeddict-item]
        part_uids = list(step.get("part_uids") or [])
        if not part_uids:
            return

        # Validation gate: drop UIDs not registered in the vehicle's known assets.
        # Degrades gracefully when no validator or no profile_id is available.
        validator = self.tools.get("part_validation")
        profile_id = str(state.get("vehicle_profile_id") or "")
        if validator is not None and profile_id:
            result = validator.validate(profile_id, part_uids)
            invalid = list(result.get("invalid") or [])
            if invalid:
                logger.warning(
                    "queue_step_commands: dropping %d unknown part_uid(s) for %s: %s",
                    len(invalid),
                    profile_id,
                    ", ".join(invalid),
                )
            part_uids = list(result.get("valid") or [])
            if not part_uids:
                logger.warning(
                    "queue_step_commands: no valid part_uids remain for step %s "
                    "— skipping 3D commands",
                    step.get("index") or 0,
                )
                return

        index = int(step.get("index") or 0)
        action = str(step.get("3d_action") or "highlight").lower()
        motion = list(step.get("motion") or [])
        if action == "explode" and motion:
            commands.append(
                {
                    "method": "explode_to_part",
                    "params": {
                        "target_part_uid": part_uids[0],
                        "up_to_step": index,
                        "motion": motion,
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

    def _build_runtime_context(
        self,
        state: DiagnosticState,
        diagnosis: dict[str, Any],
        profile_id: str,
    ) -> dict[str, Any]:
        tool = self.tools.get("part_context_lookup")
        if tool is not None:
            try:
                return tool.build(
                    vehicle_profile_id=profile_id,
                    diagnosis=diagnosis,
                    dtc_codes=list(state.get("dtc_codes") or []),
                )
            except Exception:  # noqa: BLE001
                pass
        candidates: list[str] = []
        root = diagnosis.get("root_cause_part_uid")
        if root:
            candidates.append(str(root))
        for uid in diagnosis.get("affected_part_uids") or []:
            if str(uid) not in candidates:
                candidates.append(str(uid))
        return {
            "ok": len(candidates) > 0,
            "vehicle_profile_id": profile_id,
            "candidates": candidates,
        }

    def _validate_and_enrich_runtime_steps(
        self,
        steps: list[dict[str, Any]],
        vehicle_profile_id: str,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        issues: list[str] = []
        cleaned: list[dict[str, Any]] = []
        seen_signatures: set[tuple[tuple[str, ...], str]] = set()
        removed_motion_uids: set[str] = set()
        validator = self.tools.get("part_validation")
        motion_lookup = self.tools.get("part_motion_lookup")

        for i, raw in enumerate(steps, start=1):
            step = dict(raw)
            part_uids = [str(p).strip() for p in (step.get("part_uids") or []) if str(p).strip()]
            if not part_uids:
                issues.append(f"step {i}: missing part_uids")
                continue

            if validator is not None:
                checked = validator.validate(vehicle_profile_id, part_uids)
                valid = list(checked.get("valid") or [])
                invalid = list(checked.get("invalid") or [])
                if invalid:
                    issues.append(f"step {i}: unknown part_uids {', '.join(invalid)}")
                # Keep original UIDs if none pass — queue_step_commands re-validates;
                # dropping the step entirely causes unnecessary full-plan fallback.
                part_uids = valid if valid else part_uids
            if not part_uids:
                continue

            action = str(step.get("3d_action", "highlight")).lower()
            if action not in {"highlight", "focus", "explode"}:
                action = "highlight"

            motion_items: list[dict[str, Any]] = []
            missing_motion: list[str] = []
            motion_ok = True
            if motion_lookup is not None:
                motion_out = motion_lookup.lookup(vehicle_profile_id, part_uids)
                motion_items = list(motion_out.get("motions") or [])
                missing_motion = list(motion_out.get("missing_part_uids") or [])
                motion_ok = bool(motion_out.get("ok", False))
                if missing_motion:
                    issues.append(
                        f"step {i}: missing motion metadata for {', '.join(missing_motion)}"
                    )
                if motion_out.get("error") and not missing_motion:
                    issues.append(f"step {i}: {motion_out['error']}")

            if action == "explode":
                if not motion_ok or not motion_items:
                    action = "focus"
                    motion_items = []
                    warn = str(step.get("warning") or "").strip()
                    extra = "Motion metadata unavailable; using focus action."
                    step["warning"] = f"{warn} {extra}".strip()
                else:
                    motion_items = [
                        item
                        for item in motion_items
                        if str(item.get("part_uid") or "") not in removed_motion_uids
                    ]
                    if not motion_items:
                        action = "focus"
                    else:
                        removed_motion_uids.update(
                            str(item.get("part_uid") or "")
                            for item in motion_items
                            if item.get("part_uid")
                        )

            signature = (tuple(sorted(part_uids)), str(step.get("instruction", "")).strip().lower())
            if signature in seen_signatures:
                issues.append(f"step {i}: duplicate step")
                continue
            seen_signatures.add(signature)

            step["part_uids"] = part_uids
            step["3d_action"] = action
            step["motion"] = motion_items
            cleaned.append(step)

        return cleaned[:MAX_STEPS], issues


# ── pure helpers ─────────────────────────────────────────────────────


def classify_repair_problem(details: str) -> str:
    """Classify free-text technician repair feedback into stable issue buckets."""
    text = (details or "").lower()
    if any(
        phrase in text
        for phrase in (
            "wrong diagnosis",
            "wrong part",
            "not the part",
            "does not have this component",
            "different component",
            "symptom changed",
        )
    ):
        return "possible_wrong_diagnosis"
    if any(word in text for word in ("fire", "smoke", "spark", "shock", "hot", "leak", "unsafe")):
        return "safety_issue"
    if any(word in text for word in ("strip", "stripped", "rounded", "seized", "stuck", "broken bolt", "fastener")):
        return "fastener_problem"
    if any(word in text for word in ("cracked", "damaged", "bent", "broken", "corroded")):
        return "part_damaged"
    if any(phrase in text for phrase in ("can't reach", "cannot reach", "blocked", "inaccessible", "no access")):
        return "access_blocked"
    if any(phrase in text for phrase in ("no tool", "tool missing", "need tool", "socket missing", "unavailable")):
        return "tool_unavailable"
    if any(word in text for word in ("unclear", "confusing", "ambiguous", "which", "where")):
        return "instruction_unclear"
    return "unexpected_observation"


def _format_manual_hits(hits: list[dict[str, Any]]) -> str:
    if not hits:
        return "(none)"
    lines: list[str] = []
    for hit in hits[:2]:
        source = hit.get("source") or hit.get("file") or "manual"
        page = hit.get("page")
        text = str(hit.get("text") or hit.get("content") or hit.get("caption") or "")
        text = " ".join(text.split())[:500]
        loc = f"{source} p.{page}" if page not in (None, "") else str(source)
        lines.append(f"- {loc}: {text}")
    return "\n".join(lines) if lines else "(none)"


def _synthesize_recovery_steps(
    *,
    issue_type: str,
    details: str,
    failed_step: dict[str, Any],
    remaining_steps: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    part_uids = list(failed_step.get("part_uids") or [])
    if not part_uids:
        return []
    issue_label = issue_type.replace("_", " ")
    detail_text = details or "the reported problem"
    recovery = {
        "instruction": (
            f"Pause and resolve the {issue_label} before continuing: {detail_text}."
        ),
        "tools": list(failed_step.get("tools") or []),
        "torque_nm": None,
        "warning": (
            "Do not force the part. Stop and escalate if damage or safety risk increases."
        ),
        "estimated_minutes": max(int(failed_step.get("estimated_minutes") or DEFAULT_STEP_MINUTES), 5),
        "part_uids": part_uids,
        "3d_action": "focus",
        "motion": [],
    }
    continuation: list[dict[str, Any]] = []
    for step in remaining_steps:
        item = dict(step)
        item["outcome"] = None
        item.pop("outcome_details", None)
        item.pop("blocked", None)
        continuation.append(item)
    return [recovery, *continuation]


def _prepend_safety_step(
    agent: "TroubleshootAgent",
    state: DiagnosticState,
    diagnosis: dict[str, Any],
    steps: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """If diagnosis carries safety_context, prepend Step 0 and queue its 3D command."""
    safety_ctx = list(diagnosis.get("safety_context") or [])
    if not safety_ctx:
        return steps
    affected = list(diagnosis.get("affected_part_uids") or [])
    step0 = _make_safety_step(safety_ctx, affected)
    agent.queue_step_commands(state, step0)
    return [step0] + steps


def _make_safety_step(
    safety_context: list[str],
    affected_part_uids: list[str],
) -> dict[str, Any]:
    """Build the Step 0 safety action prepended before any mechanical work."""
    return {
        "index": 0,
        "instruction": "\n".join(safety_context),
        "tools": [],
        "torque_nm": None,
        "warning": "SAFETY: Address these warnings before starting any repair.",
        "estimated_minutes": 0,
        "part_uids": affected_part_uids[:2],
        "3d_action": "highlight",
        "is_safety_step": True,
        "outcome": None,
        "motion": [],
    }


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
        step.setdefault("motion", [])
        clean.append(step)
    return clean


def _synthesize_from_plan(
    plan: dict[str, Any],
    manual_hits: list[dict[str, Any]],
    diagnosis: dict[str, Any],
    *,
    state: DiagnosticState | None = None,
) -> list[dict[str, Any]]:
    """Build steps directly from the disassembly JSON when the LLM is silent."""
    if plan.get("ok"):
        raw_steps = plan.get("steps") or []
        steps = [
            {
                "instruction": s.get("instruction", ""),
                "tools": list(s.get("tools") or []),
                "torque_nm": s.get("torque_nm"),
                "warning": s.get("warning"),
                "estimated_minutes": int(plan.get("estimated_minutes") or 10)
                // max(1, len(raw_steps)),
                "part_uids": list(s.get("part_uids") or []),
                "3d_action": "explode" if s.get("part_uids") else "highlight",
                "motion": [],
            }
            for s in raw_steps
        ]
        return _append_telemetry_verification_step(steps, diagnosis, state)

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
            "motion": [],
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
                "motion": [],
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
            "motion": [],
        }
    )
    return _append_telemetry_verification_step(generic, diagnosis, state)


def _synthesize_runtime_fallback(
    diagnosis: dict[str, Any],
    context: dict[str, Any],
    *,
    state: DiagnosticState | None = None,
) -> list[dict[str, Any]]:
    candidates = list(context.get("candidates") or [])
    target = candidates[:1] or list(diagnosis.get("affected_part_uids") or [])[:1]
    if not target:
        target = [str(diagnosis.get("root_cause_part_uid") or "").strip()]
    target = [t for t in target if t]
    if not target:
        target = ["UNKNOWN.PART"]
    steps = [
        {
            "instruction": diagnosis.get("recommended_action")
            or "Inspect the suspected component and verify connector integrity.",
            "tools": [],
            "torque_nm": None,
            "warning": "Runtime fallback plan. Confirm part selection before removal.",
            "estimated_minutes": 8,
            "part_uids": target,
            "3d_action": "focus",
            "motion": [],
        }
    ]
    return _append_telemetry_verification_step(steps, diagnosis, state)


def _append_telemetry_verification_step(
    steps: list[dict[str, Any]],
    diagnosis: dict[str, Any],
    state: DiagnosticState | None,
) -> list[dict[str, Any]]:
    targets = _telemetry_verification_targets(state)
    if not targets:
        return steps
    parts = list(diagnosis.get("affected_part_uids") or [])
    instruction = (
        "Verify live telemetry and clear fault codes after repair: "
        f"confirm {', '.join(targets)} return to normal."
    )
    steps.append(
        {
            "instruction": instruction,
            "tools": ["scan tool"],
            "torque_nm": None,
            "warning": "Do not release the vehicle until telemetry is stable and no pending codes return.",
            "estimated_minutes": 10,
            "part_uids": parts,
            "3d_action": "focus",
            "motion": [],
        }
    )
    return steps


def _telemetry_verification_targets(state: DiagnosticState | None) -> list[str]:
    if state is None:
        return []
    targets: list[str] = []
    for anomaly in _recent_anomalies(list(state.get("anomaly_flags") or [])):
        label = _sensor_label(anomaly)
        if label and label not in targets:
            targets.append(label)
    for dtc in list(state.get("dtc_codes") or [])[:5]:
        code = str(dtc.get("code") or "").strip().upper()
        if code and code not in targets:
            targets.append(code)
    return targets[:8]


def _format_telemetry_context(state: DiagnosticState) -> str:
    readings = list(state.get("sensor_readings") or [])
    anomalies = _recent_anomalies(list(state.get("anomaly_flags") or []))
    if not readings and not anomalies:
        return "(none)"

    lines: list[str] = []
    if readings:
        lines.append("Live sensor readings:")
        for r in readings[:12]:
            label = _sensor_label(r) or "?"
            value = r.get("value")
            unit = str(r.get("unit") or "").strip()
            suffix = f" {unit}" if unit else ""
            lines.append(f"- {label} = {value}{suffix}")

    if anomalies:
        if lines:
            lines.append("")
        lines.append("Active anomaly flags:")
        for a in anomalies[:10]:
            label = _sensor_label(a) or "?"
            atype = a.get("type") or a.get("method") or "anomaly"
            severity = a.get("severity") or "?"
            line = f"- {label} {atype} severity={severity}"
            if a.get("value") is not None:
                line += f" value={a['value']}"
            if a.get("threshold") is not None:
                line += f" threshold={a['threshold']}"
            if a.get("expected_range") is not None:
                line += f" expected_range={a['expected_range']}"
            trend = a.get("trend")
            if isinstance(trend, str) and trend:
                line += f" trend={trend.lower()}"
            lines.append(line)
    return "\n".join(lines)


def _recent_anomalies(
    anomalies: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    max_age_seconds: int = 120,
) -> list[dict[str, Any]]:
    if not anomalies:
        return []
    now = now or datetime.now(UTC).replace(tzinfo=None)
    cutoff = now - timedelta(seconds=max_age_seconds)
    recent: list[dict[str, Any]] = []
    for anomaly in anomalies:
        detected_at = _parse_anomaly_timestamp(anomaly.get("timestamp"))
        if detected_at is None or detected_at >= cutoff:
            recent.append(anomaly)
    return recent


def _parse_anomaly_timestamp(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def _sensor_label(item: dict[str, Any]) -> str:
    name = str(item.get("name") or "").strip()
    pid = str(item.get("pid") or item.get("sensor") or "").strip()
    if name and pid:
        return f"{name} [{pid}]"
    return name or pid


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
