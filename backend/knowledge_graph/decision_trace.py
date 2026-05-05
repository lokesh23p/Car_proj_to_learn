"""DecisionTrace CRUD for the autodiag_episodic knowledge graph.

Every diagnosis committed by the system is persisted as a ``(:DecisionTrace)``
node in ``autodiag_episodic`` BEFORE the result is sent to the UI.  When the
technician provides feedback, an ``(:Outcome)`` node is appended.

Graph note: AGE edges must connect nodes within the same graph.  DTC and
Component nodes in ``autodiag_semantic`` are not reachable from episodic, so
lightweight reference nodes (code / part_uid only) are MERGEd into episodic
before linking.

See the knowledge-graph skill and CLAUDE.md §10 for the full schema.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from backend.knowledge_graph.age_client import AsyncAGEClient, AGEClientError

logger = logging.getLogger("autodiag.knowledge_graph.decision_trace")

GRAPH = "autodiag_episodic"


def canonicalize_outcome_status(outcome: str) -> str:
    """Map raw outcome taxonomy to canonical reflector-safe statuses.

    Canonical statuses:
        - confirmed
        - denied
        - partial
    """
    normalized = str(outcome or "").strip().lower()
    if normalized in {"confirmed", "success"}:
        return "confirmed"
    if normalized in {"denied", "failed"}:
        return "denied"
    return "partial"


@dataclass
class DecisionTrace:
    """In-memory representation of a persisted DecisionTrace node."""

    id: str
    session_id: str
    timestamp: float
    decision: str
    rationale: str
    alternatives: list[dict[str, Any]]
    confidence: float
    safety_critical: bool
    vehicle_class: str = "unknown"
    dtc_codes: list[str] = field(default_factory=list)
    root_cause_part_uid: str | None = None


async def create_trace(
    age_client: AsyncAGEClient,
    session_id: str,
    diagnosis: dict[str, Any],
    dtc_codes: list[str],
    vehicle_class: str = "unknown",
) -> str:
    """Persist a new DecisionTrace node from a diagnosis dict.

    Args:
        age_client: Open :class:`AsyncAGEClient`.
        session_id: Current diagnostic session ID.
        diagnosis: A :class:`~backend.core.state.Diagnosis` dict from the engine.
        dtc_codes: Active DTC codes in the session (e.g. ``["P0301", "P0303"]``).
        vehicle_class: ``"{make}/{model}"`` string for reflector grouping, e.g.
            ``"Toyota/Corolla"``.  Defaults to ``"unknown"``.

    Returns:
        The new trace_id string (``"trace-<16hex>"``).
    """
    trace_id = f"trace-{uuid.uuid4().hex[:16]}"
    part_uid = diagnosis.get("root_cause_part_uid")
    alternatives_json = json.dumps(diagnosis.get("alternatives") or [])
    rationale = "\n".join(str(e) for e in (diagnosis.get("evidence") or []))

    try:
        # 1. Create the DecisionTrace node.
        await age_client.execute_cypher(
            graph=GRAPH,
            query="""
                CREATE (:DecisionTrace {
                    id: $id,
                    session_id: $session_id,
                    timestamp: $timestamp,
                    decision: $decision,
                    rationale: $rationale,
                    alternatives: $alternatives,
                    confidence: $confidence,
                    safety_critical: $safety_critical,
                    vehicle_class: $vehicle_class
                })
            """,
            params={
                "id": trace_id,
                "session_id": session_id,
                "timestamp": time.time(),
                "decision": str(diagnosis.get("summary") or ""),
                "rationale": rationale,
                "alternatives": alternatives_json,
                "confidence": float(diagnosis.get("confidence") or 0.0),
                "safety_critical": bool(diagnosis.get("safety_critical") or False),
                "vehicle_class": vehicle_class,
            },
        )

        # 2. MERGE reference DTC nodes (lightweight: code only) and link.
        for code in dtc_codes:
            if not code:
                continue
            await age_client.execute_cypher(
                graph=GRAPH,
                query="""
                    MATCH (t:DecisionTrace {id: $trace_id})
                    MERGE (d:DTC {code: $code})
                    MERGE (t)-[:RELATED_DTC]->(d)
                """,
                params={"trace_id": trace_id, "code": code},
            )

        # 3. MERGE reference Component node and link AFFECTS edge.
        if part_uid:
            await age_client.execute_cypher(
                graph=GRAPH,
                query="""
                    MATCH (t:DecisionTrace {id: $trace_id})
                    MERGE (c:Component {part_uid: $part_uid})
                    MERGE (t)-[:AFFECTS]->(c)
                """,
                params={"trace_id": trace_id, "part_uid": part_uid},
            )

    except AGEClientError as exc:
        logger.error("create_trace failed for session %s: %s", session_id, exc)
        raise

    logger.info(
        "DecisionTrace created: id=%s session=%s confidence=%.2f dtcs=%s part=%s",
        trace_id, session_id, float(diagnosis.get("confidence") or 0.0),
        dtc_codes, part_uid or "-",
    )
    return trace_id


async def update_outcome(
    age_client: AsyncAGEClient,
    trace_id: str,
    outcome: str,
    score: float,
    failure_reason: str | None = None,
    technician_id: str | None = None,
) -> str:
    """Append an Outcome node to an existing DecisionTrace.

    The episodic graph is append-only: never update or delete DecisionTrace
    nodes, only add Outcome nodes.

    Args:
        age_client: Open :class:`AsyncAGEClient`.
        trace_id: ID of the DecisionTrace to annotate.
        outcome: Raw outcome label. Canonicalized to ``confirmed|denied|partial``.
        score: Normalised feedback score in [0, 1] (rating / 5.0).
        failure_reason: Free-text technician correction note.
        technician_id: Optional technician identifier for audit.

    Returns:
        The new outcome_id string.
    """
    outcome_id = f"outcome-{uuid.uuid4().hex[:12]}"
    canonical_status = canonicalize_outcome_status(outcome)
    rating = max(1, min(5, round(score * 5)))

    try:
        await age_client.execute_cypher(
            graph=GRAPH,
            query="""
                MATCH (t:DecisionTrace {id: $trace_id})
                CREATE (o:Outcome {
                    id: $outcome_id,
                    status: $status,
                    raw_status: $raw_status,
                    feedback_rating: $rating,
                    technician_correction: $correction,
                    technician_id: $technician_id,
                    timestamp: $timestamp
                })
                CREATE (t)-[:HAS_OUTCOME]->(o)
            """,
            params={
                "trace_id": trace_id,
                "outcome_id": outcome_id,
                "status": canonical_status,
                "raw_status": str(outcome or ""),
                "rating": rating,
                "correction": failure_reason or "",
                "technician_id": technician_id or "",
                "timestamp": time.time(),
            },
        )
    except AGEClientError as exc:
        logger.error("update_outcome failed for trace %s: %s", trace_id, exc)
        raise

    logger.info(
        "Outcome recorded: id=%s trace=%s status=%s rating=%d",
        outcome_id, trace_id, canonical_status, rating,
    )
    return outcome_id
