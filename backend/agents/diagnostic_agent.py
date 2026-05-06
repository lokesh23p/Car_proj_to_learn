"""Diagnostic agent — root-cause analysis from DTCs, sensors, and KG patterns.

Pipeline (per ENGG_DOC.md §6.4 and the ``langgraph-agents`` skill):

1. **Scan if needed** — when ``state['dtc_codes']`` is empty, call the
   ``obd_scanner`` tool (if registered) to pull a fresh list.
2. **Resolve DTCs → parts** — for every code, call ``dtc_resolver`` to get
   candidate ``part_uid``\\ s, severity, and known co-occurrences.
3. **Query the Semantic graph** — fetch ``CAUSED_BY`` weights for each
   ``(DTC, part_uid)`` pair. The Apache AGE call is stubbed out behind a
   small in-memory dict so tests don't need a live database.
4. **LLM synthesis** — render the full context into ``DIAGNOSTIC_PROMPT`` and
   ask the LLM (via :class:`backend.adapters.llm_router.LLMRouter`) for a
   JSON ``diagnoses`` array.

After parsing, the agent applies the human-in-loop **confidence gate**:

================================  ===========================================
Max confidence                    Action
================================  ===========================================
``≥ 0.85``                        Auto-act → ``next_agent='troubleshoot'``
``≥ 0.65`` (and < 0.85)           Pause   → emit ``request_confirmation``
``< 0.65``                        Escalate → emit ``escalate_to_technician``
================================  ===========================================

Diagnoses go into ``state['diagnoses']``, 3D commands go into
``state['pending_commands']`` for the bridge to drain, and a full audit
entry is appended to ``state['audit_log']``.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import logging
import os
import re
import time
import uuid
from typing import Any

from backend.core.interfaces.agent_interface import AgentInterface
from backend.core.state import DiagnosticState

logger = logging.getLogger("autodiag.agents.diagnostic")


GATE_AUTO = 0.85
GATE_HUMAN = 0.65
CO_OCCURRENCE_BOOST = 0.10
MAX_CONFIDENCE = 0.95
ANOMALY_RECENCY_SECONDS = 120

SAFETY_ACTION_MAP: dict[str, str] = {
    "coolant_temp": "Turn off engine immediately to prevent overheating damage",
    "rpm": "Do not rev engine — investigate immediately",
    "fuel_pressure": "Risk of fuel leak — ensure no ignition sources nearby",
    "battery_voltage": "Check for electrical short before proceeding",
}
_SAFETY_ACTION_DEFAULT = "Exercise caution — abnormal reading detected"


def _rag_disabled() -> bool:
    return (os.getenv("AUTODIAG_DISABLE_RAG", "0").strip().lower() in {"1", "true", "yes", "on"})


DIAGNOSTIC_PROMPT = """You are the diagnostic specialist for an automotive AI.
Given vehicle telemetry and knowledge graph evidence, return JSON describing
the most likely root causes.

## Vehicle context
- Make/Model/Year: {make} {model} {year}
- VIN: {vin}
- Mileage: {mileage}
- Profile id: {vehicle_profile_id}

## DTCs detected (with freeze frame)
{dtc_block}

## Live sensor readings
{sensor_block}

## Knowledge graph CAUSED_BY edges (weight DESC)
{kg_block}

## Historical anomalies
{anomaly_block}

If an anomaly trend is 'rising' and severity is 'critical', this indicates an
actively worsening condition. Consider recommending immediate action.

## Service manual context
{manual_context_block}

## Selected part (from 3D twin, if any)
{selected_part_block}

## Task
Return ONLY a JSON object with this exact shape:

{{
  "diagnoses": [
    {{
      "cause": "short root-cause sentence",
      "confidence": 0.0,
      "evidence": ["citation 1", "citation 2"],
      "affected_part_uids": ["DOMAIN.SYSTEM..."],
      "severity": "info" | "warning" | "critical",
      "recommended_action": "what the technician should do next",
      "alternatives": [
        {{
          "label": "Alternative cause label",
          "partUid": "DOMAIN.SYSTEM...",
          "confidence": 0.0,
          "description": "brief description"
        }}
      ]
    }}
  ]
}}

Rules:
- Order diagnoses by confidence DESC.
- Confidence is a calibrated probability in [0, 1].
- Cite the DTC code and the KG weight in `evidence`.
- Only use part_uids that appeared in the DTC resolver output.
- For safety-critical systems (brakes, SRS, steering, fuel), be conservative.
- Include 1-3 alternatives per diagnosis (other plausible root causes with lower confidence).
- If only one root cause is plausible, omit the alternatives array or leave it empty.
"""


class DiagnosticAgent(AgentInterface):
    """ReAct-style root-cause agent. See module docstring for the pipeline."""

    name = "diagnostic"

    def __init__(
        self,
        llm: Any | None = None,
        tools: dict[str, Any] | None = None,
        kg_weights: dict[str, dict[str, float]] | None = None,
        age_client: Any | None = None,
    ) -> None:
        super().__init__(llm=llm, tools=tools)
        # Fallback stub: {dtc_code: {part_uid: weight}}.
        # Used when age_client=None so unit tests remain hermetic.
        self._kg_weights: dict[str, dict[str, float]] = kg_weights or {}
        # Real AGE client (AsyncAGEClient). Any-typed to avoid circular imports.
        self._age_client = age_client

    async def execute(self, state: DiagnosticState) -> DiagnosticState:
        start = time.time()
        session_id = str(state.get("session_id") or "unknown")
        logger.info(
            "diagnostic.start session=%s dtcs=%d sensors=%d selected_part=%s",
            session_id,
            len(state.get("dtc_codes") or []),
            len(state.get("sensor_readings") or []),
            state.get("selected_part_uid") or "-",
        )

        # ── Step 1: scan if no DTCs ──────────────────────────────────
        scan_status = await self._maybe_scan(state)

        dtc_codes = state.get("dtc_codes") or []
        if not dtc_codes:
            return self._finalize_no_dtcs(state, start, scan_status)

        # ── Step 2: resolve each DTC to parts ───────────────────────
        profile_id = state.get("vehicle_profile_id") or ""
        resolved = self._resolve_dtcs(dtc_codes, profile_id)

        # ── Step 3: KG CAUSED_BY weights ────────────────────────────
        kg_evidence = await self._kg_lookup(resolved)

        # ── Step 3.5: fetch manual excerpts per DTC ──────────────────
        manual_context = await self._fetch_manual_context(state, resolved)

        # ── Step 4: LLM synthesis ───────────────────────────────────
        prompt = self._render_prompt(state, resolved, kg_evidence, manual_context)
        raw_text, llm_error = await self._call_llm(prompt)
        logger.info(
            "diagnostic.llm session=%s raw_len=%d llm_error=%s",
            session_id,
            len(raw_text or ""),
            llm_error or "none",
        )
        diagnoses = self._parse_diagnoses(raw_text)
        logger.info(
            "diagnostic.parse session=%s parsed_diagnoses=%d",
            session_id,
            len(diagnoses),
        )

        if not diagnoses:
            diagnoses = self._fallback_diagnosis(
                resolved,
                kg_evidence,
                llm_error,
                raw_llm_text=raw_text,
            )
            logger.warning(
                "diagnostic.fallback session=%s reason=%s",
                session_id,
                llm_error or "parse failure",
            )

        diagnoses = self._apply_co_occurrence_boost(diagnoses, dtc_codes, resolved)
        diagnoses = self._stamp_ids(diagnoses)

        # ── attach safety context from critical anomalies ────────────
        safety_ctx = _build_safety_context(state.get("anomaly_flags") or [])
        for d in diagnoses:
            d["safety_context"] = safety_ctx

        # ── store + emit 3D commands + gate ─────────────────────────
        state["diagnoses"] = list(state.get("diagnoses") or []) + diagnoses
        self._emit_3d_commands(state, diagnoses)

        max_conf = max((d.get("confidence", 0.0) for d in diagnoses), default=0.0)
        gate_action, next_agent = self._apply_gate(state, max_conf)

        state["next_agent"] = next_agent  # type: ignore[typeddict-item]

        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "diagnose",
                "inputs": {
                    "dtc_count": len(dtc_codes),
                    "dtc_codes": [d.get("code") for d in dtc_codes],
                    "vehicle_profile_id": profile_id,
                    "scan_status": scan_status,
                },
                "outputs": {
                    "diagnosis_count": len(diagnoses),
                    "max_confidence": round(max_conf, 4),
                    "gate_action": gate_action,
                    "next_agent": next_agent,
                    "llm_error": llm_error,
                },
            }
        )
        logger.info(
            "diagnostic.end session=%s produced=%d max_conf=%.2f gate=%s next=%s",
            session_id,
            len(diagnoses),
            max_conf,
            gate_action,
            next_agent,
        )

        # Write this turn's assistant message so the bridge always shows current
        # text, not a stale message left by a prior agent (e.g. knowledge agent).
        if diagnoses:
            top = diagnoses[0]
            msg_text = str(top.get("summary") or top.get("cause") or "Diagnosis produced.")
            action = str(top.get("recommended_action") or "").strip()
            if action:
                msg_text = f"{msg_text} Recommended: {action}"
        else:
            msg_text = "No diagnosis could be produced. Technician review required."
        state.setdefault("messages", []).append({"role": "assistant", "content": msg_text})

        return state

    # ── step helpers ─────────────────────────────────────────────────

    async def _maybe_scan(self, state: DiagnosticState) -> str:
        if state.get("dtc_codes"):
            return "skipped"
        scanner = self.tools.get("obd_scanner")
        if scanner is None:
            return "no_scanner"
        try:
            result = await scanner.run({"mode": "03"})
            if isinstance(result, dict) and result.get("ok") and result.get("dtcs"):
                state["dtc_codes"] = list(result["dtcs"])
                return "scanned"
            return "scan_empty"
        except Exception as exc:  # noqa: BLE001
            logger.warning("obd_scanner failed: %s", exc)
            return f"scan_error: {type(exc).__name__}"

    def _resolve_dtcs(
        self, dtc_codes: list[dict[str, Any]], profile_id: str
    ) -> dict[str, dict[str, Any]]:
        resolver = self.tools.get("dtc_resolver")
        out: dict[str, dict[str, Any]] = {}
        for dtc in dtc_codes:
            code = (dtc.get("code") or "").upper()
            if not code:
                continue
            if resolver is None:
                out[code] = {
                    "ok": False,
                    "code": code,
                    "part_uids": [],
                    "co_occurs_with": [],
                    "match_type": "none",
                    "inferred": False,
                    "severity": dtc.get("severity", "info"),
                    "description": dtc.get("description", ""),
                }
                continue
            try:
                out[code] = resolver.resolve(code, profile_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("dtc_resolver failed for %s: %s", code, exc)
                out[code] = {
                    "ok": False,
                    "code": code,
                    "part_uids": [],
                    "co_occurs_with": [],
                    "match_type": "none",
                    "inferred": False,
                    "severity": "info",
                    "description": "",
                    "error": str(exc),
                }
        return out

    async def _kg_lookup(
        self, resolved: dict[str, dict[str, Any]]
    ) -> dict[str, list[tuple[str, float]]]:
        """Return CAUSED_BY edges (part_uid, weight) sorted by weight DESC.

        Dispatches to the real Apache AGE query when ``self._age_client`` is
        set; otherwise falls back to the in-memory stub so unit tests remain
        hermetic without a live database.
        """
        if self._age_client is not None:
            return await self._kg_lookup_age(resolved)
        # Stub path — used by unit tests (age_client=None)
        out: dict[str, list[tuple[str, float]]] = {}
        for code, info in resolved.items():
            edges: list[tuple[str, float]] = []
            weights = self._kg_weights.get(code, {})
            for part_uid in info.get("part_uids", []):
                w = weights.get(part_uid)
                if w is not None:
                    edges.append((part_uid, float(w)))
            edges.sort(key=lambda pair: pair[1], reverse=True)
            out[code] = edges
        return out

    async def _kg_lookup_age(
        self, resolved: dict[str, dict[str, Any]]
    ) -> dict[str, list[tuple[str, float]]]:
        """Query autodiag_semantic for CAUSED_BY edges via Apache AGE Cypher.

        Fetches all CAUSED_BY edges for the DTC code, then filters to the
        part_uids already known from dtc_mesh_map.  Avoids AGE's list-param
        ``IN $list`` which has known version-specific inconsistencies.
        """
        out: dict[str, list[tuple[str, float]]] = {}
        for code, info in resolved.items():
            part_uids: set[str] = set(info.get("part_uids") or [])
            if not part_uids:
                out[code] = []
                continue
            try:
                rows = await self._age_client.execute_cypher(
                    graph="autodiag_semantic",
                    query="""
                        MATCH (d:DTC {code: $code})-[r:CAUSED_BY]->(c:Component)
                        RETURN c.part_uid AS part_uid, r.weight AS weight
                        ORDER BY r.weight DESC
                    """,
                    params={"code": code},
                    columns=["part_uid", "weight"],
                )
                out[code] = [
                    (r["part_uid"], float(r["weight"]))
                    for r in rows
                    if r["part_uid"] in part_uids
                ]
            except Exception:
                logger.warning("KG lookup failed for %s — returning empty edges", code)
                out[code] = []
        return out

    def _resolve_retriever(self) -> Any | None:
        """Return the best available retriever.

        Prefers the underlying ``RagRetriever`` from the manuals MCP server
        module (avoids JSON-string serialisation overhead). Falls back to a
        directly-registered ``rag_retriever`` tool.
        """
        manuals_server = self.tools.get("manuals_server")
        if manuals_server is not None:
            try:
                return manuals_server._require_retriever()
            except Exception as exc:  # noqa: BLE001
                logger.warning("could not get retriever from manuals_server: %s", exc)
        return self.tools.get("rag_retriever")

    async def _fetch_manual_context(
        self,
        state: DiagnosticState,
        resolved: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Fetch up to 6 manual chunks for the top 3 DTCs.

        For each DTC (up to 3), queries the retriever with "{code} {description}"
        and collects up to 2 chunks, deduplicating by id/source:page.

        Args:
            state: Current diagnostic state (provides vehicle_profile_id).
            resolved: DTC resolve results keyed by DTC code.

        Returns:
            Deduplicated list of chunk dicts, capped at 6 total.
        """
        if _rag_disabled():
            logger.info("diagnostic.rag bypass enabled — skipping manual context retrieval")
            return []

        retriever = self._resolve_retriever()
        if retriever is None:
            return []
        vehicle = state.get("vehicle_profile_id") or ""
        if not vehicle:
            return []
        seen_ids: set[str] = set()
        hits: list[dict[str, Any]] = []
        for code, info in list(resolved.items())[:3]:
            description = info.get("description", "")
            query = f"{code} {description}".strip()
            try:
                results = retriever.search_manual(query, vehicle, top_k=2)
            except Exception as exc:  # noqa: BLE001
                logger.warning("manual context fetch failed for %s: %s", code, exc)
                continue
            for chunk in results:
                chunk_id = str(
                    chunk.get("id") or f"{chunk.get('source')}:{chunk.get('page')}"
                )
                if chunk_id not in seen_ids:
                    seen_ids.add(chunk_id)
                    hits.append(chunk)
            if len(hits) >= 6:
                break
        return hits[:6]

    def _render_prompt(
        self,
        state: DiagnosticState,
        resolved: dict[str, dict[str, Any]],
        kg_evidence: dict[str, list[tuple[str, float]]],
        manual_context: list[dict[str, Any]] | None = None,
    ) -> str:
        return DIAGNOSTIC_PROMPT.format(
            make=state.get("make", "unknown"),
            model=state.get("model", "unknown"),
            year=state.get("year", "unknown"),
            vin=state.get("vin", "unknown"),
            mileage=state.get("mileage", "unknown"),  # type: ignore[arg-type]
            vehicle_profile_id=state.get("vehicle_profile_id", "unknown"),
            dtc_block=_format_dtc_block(state.get("dtc_codes") or [], resolved),
            sensor_block=_format_sensor_block(state.get("sensor_readings") or []),
            kg_block=_format_kg_block(kg_evidence),
            anomaly_block=_format_anomaly_block(
                _filter_recent_anomalies(state.get("anomaly_flags") or [])
            ),
            manual_context_block=_format_manual_context_block(manual_context or []),
            selected_part_block=_format_selected_part(state.get("selected_part_uid")),
        )

    async def _call_llm(self, prompt: str) -> tuple[str, str | None]:
        if self.llm is None:
            return "", "no llm configured"
        try:
            response = await self.llm.complete(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=1600,
                # max_tokens=800,
                temperature=0.1,
                response_format={"type": "json_object"},
            )
            text = getattr(response, "text", "") or ""
            if getattr(response, "is_error", False):
                return text, getattr(response, "error", "llm error")
            return text, None
        except Exception as exc:  # noqa: BLE001
            logger.warning("diagnostic llm call failed: %s", exc)
            return "", f"{type(exc).__name__}: {exc}"

    def _parse_diagnoses(self, raw_text: str) -> list[dict[str, Any]]:
        """Extract the ``diagnoses`` array from the LLM JSON response."""
        if not raw_text.strip():
            return []
        payload = _extract_json_object(raw_text)
        if not payload:
            return []
        items: Any = payload.get("diagnoses")
        if not isinstance(items, list):
            # Accept common schema drift variants from LLMs:
            # - "diagnosis": [...]
            # - single diagnosis object at top level
            alt = payload.get("diagnosis")
            if isinstance(alt, list):
                items = alt
            elif isinstance(alt, dict):
                items = [alt]
            elif "cause" in payload or "summary" in payload:
                items = [payload]
            else:
                return []
        clean: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            cause = str(item.get("cause") or item.get("summary") or "")[:500]
            confidence = _safe_confidence(item.get("confidence"))
            evidence = item.get("evidence") or item.get("reasoning") or []
            affected = item.get("affected_part_uids")
            if not isinstance(affected, list):
                affected = item.get("affectedPartUids")
            if not isinstance(affected, list):
                affected = []
            raw_alts = item.get("alternatives")
            if not isinstance(raw_alts, list):
                raw_alts = []
            alternatives = [
                {
                    "label": str(a.get("label") or a.get("cause") or "")[:200],
                    "partUid": str(a.get("partUid") or a.get("part_uid") or ""),
                    "confidence": _safe_confidence(a.get("confidence")),
                    "description": str(a.get("description") or "")[:300],
                }
                for a in raw_alts
                if isinstance(a, dict) and (a.get("label") or a.get("cause"))
            ]
            clean.append(
                {
                    "cause": cause,
                    "summary": cause,
                    "confidence": confidence,
                    "evidence": [str(e) for e in evidence][:10],
                    "affected_part_uids": [str(p) for p in affected],
                    "severity": str(item.get("severity", "warning")),
                    "recommended_action": str(
                        item.get("recommended_action")
                        or item.get("recommendedAction")
                        or item.get("recommendation")
                        or ""
                    ),
                    "alternatives": alternatives,
                }
            )
        return clean

    def _fallback_diagnosis(
        self,
        resolved: dict[str, dict[str, Any]],
        kg_evidence: dict[str, list[tuple[str, float]]],
        llm_error: str | None,
        raw_llm_text: str = "",
    ) -> list[dict[str, Any]]:
        """Emit a low-confidence stub when the LLM fails or returns nothing."""
        affected: list[str] = []
        for code, info in resolved.items():
            for p in info.get("part_uids", []):
                if p not in affected:
                    affected.append(p)
        cause = (
            "Unable to synthesize a diagnosis from the available evidence. "
            "Technician review required."
        )
        parse_hint = (raw_llm_text or "").strip().replace("\n", " ")[:220]
        return [
            {
                "cause": cause,
                "summary": cause,
                "confidence": 0.30,
                "evidence": [
                    f"DTCs: {list(resolved.keys())}",
                    f"llm_error: {llm_error or 'parse failure'}",
                    f"llm_raw_sample: {parse_hint}" if parse_hint else "llm_raw_sample: (empty)",
                ],
                "affected_part_uids": affected,
                "severity": "warning",
                "recommended_action": "Escalate to technician for manual review.",
                "alternatives": [],
            }
        ]

    def _apply_co_occurrence_boost(
        self,
        diagnoses: list[dict[str, Any]],
        dtc_codes: list[dict[str, Any]],
        resolved: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if len(dtc_codes) < 2:
            return diagnoses
        codes = {(d.get("code") or "").upper() for d in dtc_codes}
        boost = 0.0

        # Trigger 1: direct co-occurrence — A.co_occurs_with contains B.
        for code in codes:
            info = resolved.get(code) or {}
            if set(info.get("co_occurs_with") or []) & (codes - {code}):
                boost = CO_OCCURRENCE_BOOST
                break

        # Trigger 2: transitive — two DTCs share a co-occurring third code.
        # Captures sibling misfires (P0301 + P0303 both list P0300) where the
        # map doesn't enumerate every pairing.
        if boost == 0.0:
            seen_co: dict[str, str] = {}
            for code in codes:
                for sibling in (resolved.get(code) or {}).get("co_occurs_with") or []:
                    if sibling in codes:
                        continue
                    if sibling in seen_co and seen_co[sibling] != code:
                        boost = CO_OCCURRENCE_BOOST
                        break
                    seen_co[sibling] = code
                if boost:
                    break

        # Trigger 3: same-system — multiple DTCs inside one OBD system class.
        if boost == 0.0:
            systems = {
                (resolved.get(c) or {}).get("system", "")
                for c in codes
                if (resolved.get(c) or {}).get("system")
            }
            if len(systems) == 1 and len(codes) >= 2:
                boost = CO_OCCURRENCE_BOOST

        if boost == 0.0:
            return diagnoses
        for d in diagnoses:
            d["confidence"] = min(MAX_CONFIDENCE, _clip01(d.get("confidence", 0.0) + boost))
            d.setdefault("evidence", []).append(
                f"co-occurrence boost applied (+{boost:.2f})"
            )
        return diagnoses

    @staticmethod
    def _stamp_ids(diagnoses: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for d in diagnoses:
            d.setdefault("id", f"diag-{uuid.uuid4().hex[:8]}")
        return diagnoses

    def _emit_3d_commands(
        self, state: DiagnosticState, diagnoses: list[dict[str, Any]]
    ) -> None:
        if not diagnoses:
            return
        top = diagnoses[0]
        affected = list(top.get("affected_part_uids") or [])
        if not affected:
            return
        validator = self.tools.get("part_validation")
        profile_id = str(state.get("vehicle_profile_id") or "")
        if validator is not None and profile_id:
            result = validator.validate(profile_id, affected)
            invalid = list(result.get("invalid") or [])
            if invalid:
                logger.warning(
                    "_emit_3d_commands: dropping %d unknown part_uid(s) for %s: %s",
                    len(invalid),
                    profile_id,
                    ", ".join(invalid),
                )
            affected = list(result.get("valid") or [])
        if not affected:
            return
        commands = state.setdefault("pending_commands", [])  # type: ignore[typeddict-item]
        commands.append(
            {
                "method": "highlight_parts",
                "params": {
                    "part_uids": affected,
                    "severity": top.get("severity", "warning"),
                    "pulse_speed": 1.0,
                },
            }
        )
        commands.append(
            {
                "method": "focus_part",
                "params": {
                    "part_uid": affected[0],
                    "zoom_level": 0.6,
                    "animate": True,
                },
            }
        )

    def _apply_gate(
        self, state: DiagnosticState, max_conf: float
    ) -> tuple[str, str]:
        """Return (gate_action, next_agent) and emit any bridge commands."""
        commands = state.setdefault("pending_commands", [])  # type: ignore[typeddict-item]
        if max_conf >= GATE_AUTO:
            return "auto", "troubleshoot"
        if max_conf >= GATE_HUMAN:
            recent = list((state.get("diagnoses") or [])[-3:])
            primary = recent[0] if recent else {}
            primary_label = str(
                primary.get("summary") or primary.get("cause") or "Primary diagnosis"
            )[:200]
            primary_parts = primary.get("affected_part_uids") or []
            primary_part = (
                str(primary.get("root_cause_part_uid") or "").strip()
                or (str(primary_parts[0]).strip() if primary_parts else "")
            )
            alternatives: list[dict[str, Any]] = []
            if primary_label:
                alternatives.append(
                    {
                        "label": primary_label,
                        "partUid": primary_part or None,
                        "confidence": float(primary.get("confidence", 0.0) or 0.0),
                        "description": str(primary.get("recommended_action") or "")[:300] or None,
                    }
                )

            # Prefer model-provided alternatives from the primary diagnosis.
            for alt in list(primary.get("alternatives") or [])[:2]:
                if not isinstance(alt, dict):
                    continue
                label = str(alt.get("label") or alt.get("cause") or "").strip()[:200]
                if not label:
                    continue
                alternatives.append(
                    {
                        "label": label,
                        "partUid": str(alt.get("partUid") or alt.get("part_uid") or "").strip() or None,
                        "confidence": float(alt.get("confidence", 0.0) or 0.0),
                        "description": str(alt.get("description") or "")[:300] or None,
                    }
                )

            # Fallback: use other high-ranking diagnoses as alternatives.
            if len(alternatives) < 2:
                for diag in recent[1:]:
                    label = str(diag.get("summary") or diag.get("cause") or "").strip()[:200]
                    if not label:
                        continue
                    parts = diag.get("affected_part_uids") or []
                    part_uid = (
                        str(diag.get("root_cause_part_uid") or "").strip()
                        or (str(parts[0]).strip() if parts else "")
                    )
                    alternatives.append(
                        {
                            "label": label,
                            "partUid": part_uid or None,
                            "confidence": float(diag.get("confidence", 0.0) or 0.0),
                            "description": str(diag.get("recommended_action") or "")[:300] or None,
                        }
                    )
                    if len(alternatives) >= 3:
                        break

            commands.append(
                {
                    "method": "request_confirmation",
                    "params": {
                        "request_id": f"confirm-{uuid.uuid4().hex[:10]}",
                        "question": (
                            f"Agent confidence is {round(max_conf * 100)}%. "
                            "Choose the diagnosis to continue with."
                        ),
                        "alternatives": alternatives[:3],
                        # Backward-compatible fields for older clients/loggers:
                        "max_confidence": round(max_conf, 4),
                        "diagnoses": [
                            {"id": d.get("id"), "cause": d.get("cause")}
                            for d in recent
                        ],
                    },
                }
            )
            return "human", "waiting_human"
        commands.append(
            {
                "method": "escalate_to_technician",
                "params": {
                    "max_confidence": round(max_conf, 4),
                    "reason": "confidence below human-gate threshold",
                },
            }
        )
        return "escalate", "END"

    def _finalize_no_dtcs(
        self, state: DiagnosticState, start: float, scan_status: str
    ) -> DiagnosticState:
        state["next_agent"] = "supervisor"
        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "diagnose",
                "inputs": {"dtc_count": 0, "scan_status": scan_status},
                "outputs": {
                    "diagnosis_count": 0,
                    "next_agent": "supervisor",
                    "note": "no DTCs available — returning to supervisor",
                },
            }
        )
        logger.info("diagnostic skipped: no DTCs (scan_status=%s)", scan_status)
        return state


# ── pure helpers ─────────────────────────────────────────────────────


def _build_safety_context(anomaly_flags: list[dict[str, Any]]) -> list[str]:
    """Build human-readable safety warnings from critical-severity anomalies.

    Called by the diagnostic agent after diagnosis generation so the
    troubleshoot agent can prepend a Step 0 safety check before any
    mechanical work begins.
    """
    result: list[str] = []
    for a in anomaly_flags:
        if (a.get("severity") or "").lower() != "critical":
            continue
        pid = str(a.get("pid") or a.get("name") or "?")
        pid_key = str(a.get("name") or a.get("pid") or "").lower()
        value = a.get("value")
        threshold = a.get("threshold")
        trend = str(a.get("trend") or "").lower()
        action = SAFETY_ACTION_MAP.get(pid_key, _SAFETY_ACTION_DEFAULT)
        if trend == "rising":
            msg = f"CRITICAL: {pid} is at {value} and RISING. {action}"
        elif threshold is not None:
            msg = f"WARNING: {pid} is at {value} (critical threshold: {threshold}). {action}"
        else:
            msg = f"WARNING: {pid} is at {value}. {action}"
        result.append(msg)
    return result


# ── pure formatting helpers ──────────────────────────────────────────


def _clip01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def _safe_confidence(value: Any) -> float:
    """Parse confidence defensively; fallback to 0.0 on malformed values."""
    try:
        return _clip01(float(value))
    except (TypeError, ValueError):
        return 0.0


def _format_dtc_block(
    dtc_codes: list[dict[str, Any]], resolved: dict[str, dict[str, Any]]
) -> str:
    if not dtc_codes:
        return "(none)"
    lines: list[str] = []
    for d in dtc_codes:
        code = (d.get("code") or "").upper()
        info = resolved.get(code) or {}
        lines.append(
            f"- {code} [{info.get('severity', d.get('severity', 'info'))}]: "
            f"{info.get('description') or d.get('description', '')}"
        )
        parts = info.get("part_uids") or []
        if parts:
            lines.append(f"    candidate parts: {', '.join(parts[:6])}")
        if d.get("freeze_frame"):
            lines.append(f"    freeze frame: {d['freeze_frame']}")
    return "\n".join(lines)


def _format_sensor_block(readings: list[dict[str, Any]]) -> str:
    if not readings:
        return "(none)"
    return "\n".join(
        f"- {r.get('name', r.get('pid', '?'))} = {r.get('value')} {r.get('unit', '')}".rstrip()
        for r in readings[:20]
    )


def _format_kg_block(kg_evidence: dict[str, list[tuple[str, float]]]) -> str:
    if not kg_evidence or not any(kg_evidence.values()):
        return "(no graph evidence)"
    lines: list[str] = []
    for code, edges in kg_evidence.items():
        if not edges:
            continue
        for part_uid, weight in edges[:5]:
            lines.append(f"- {code} -[CAUSED_BY w={weight:.2f}]-> {part_uid}")
    return "\n".join(lines) if lines else "(no graph evidence)"


def _filter_recent_anomalies(
    anomalies: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    max_age_seconds: int = ANOMALY_RECENCY_SECONDS,
) -> list[dict[str, Any]]:
    """Keep recent anomalies for LLM context without mutating session history."""
    if not anomalies:
        return []
    now = now or datetime.now(UTC).replace(tzinfo=None)
    cutoff = now - timedelta(seconds=max_age_seconds)
    kept: list[dict[str, Any]] = []
    filtered = 0
    for anomaly in anomalies:
        detected_at = _parse_anomaly_timestamp(anomaly.get("timestamp"))
        if detected_at is None or detected_at >= cutoff:
            kept.append(anomaly)
        else:
            filtered += 1
    logger.info(
        "Filtered %d stale anomalies (older than %ds), kept %d recent",
        filtered,
        max_age_seconds,
        len(kept),
    )
    return kept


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


def _format_anomaly_block(
    anomalies: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> str:
    if not anomalies:
        return "(none)"
    now = now or datetime.now(UTC).replace(tzinfo=None)
    lines: list[str] = []
    for a in anomalies[:10]:
        pid_name = a.get("pid") or a.get("name") or "?"
        # Prefer 'type' over 'method': z-score uses type="z_score" but method="zscore".
        atype = a.get("type") or a.get("method") or "?"
        severity = a.get("severity") or "?"

        if atype == "threshold":
            value = a.get("value")
            threshold = a.get("threshold")
            line = f"- {pid_name} ({atype}) severity={severity}"
            if value is not None:
                line += f" value={value:.2f}"
            if threshold is not None:
                line += f" threshold={threshold:.2f}"
        elif atype == "z_score":
            z = a.get("z_score")
            mean = a.get("mean")
            std = a.get("std")
            line = f"- {pid_name} ({atype}) severity={severity}"
            if z is not None:
                line += f" z={z:.2f}"
            if mean is not None:
                line += f" mean={mean:.2f}"
            if std is not None:
                line += f" std={std:.2f}"
        elif atype == "isolation_forest":
            score = a.get("anomaly_score")
            if score is None:
                score = a.get("score")
            line = f"- {pid_name} ({atype}) severity={severity}"
            if score is not None:
                line += f" anomaly_score={score:.2f}"
        else:
            value = a.get("value")
            score = a.get("score")
            line = f"- {pid_name} ({atype}) severity={severity}"
            if value is not None:
                line += f" value={value}"
            if score is not None:
                line += f" score={score}"

        trend = a.get("trend")
        if isinstance(trend, str) and trend:
            line += f" trend={trend.upper()}"

        age = _format_anomaly_age(a.get("timestamp"), now)
        if age:
            line += f" [{age} ago]"
        lines.append(line)
    return "\n".join(lines)


def _format_anomaly_age(raw: Any, now: datetime) -> str | None:
    detected_at = _parse_anomaly_timestamp(raw)
    if detected_at is None:
        return None
    seconds = max(0, int((now - detected_at).total_seconds()))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    return f"{hours}h"


def _format_selected_part(part_uid: str | None) -> str:
    return part_uid or "(none)"


def _format_manual_context_block(chunks: list[dict[str, Any]]) -> str:
    """Format manual chunks into a numbered reference block for the prompt.

    Args:
        chunks: List of retriever result dicts with ``source``, ``page``,
            ``section``, and ``text`` fields.

    Returns:
        Formatted string with numbered entries, or ``"(none)"`` when empty.
    """
    if not chunks:
        return "(none)"
    lines: list[str] = []
    for i, chunk in enumerate(chunks, start=1):
        header = f"[M{i}] {chunk.get('source', '?')} p.{chunk.get('page', '?')}"
        if chunk.get("section"):
            header += f" — {chunk['section']}"
        lines.append(header)
        lines.append(f"    {chunk.get('text', '')[:400]}")
    return "\n".join(lines)


_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """Pull a JSON object out of an LLM response, tolerating code fences."""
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
    # Last resort: slice from the first { to the last }.
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        try:
            parsed = json.loads(text[first : last + 1])
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None
