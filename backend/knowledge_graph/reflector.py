# backend/knowledge_graph/reflector.py
"""ACE Reflector — pattern detection over DecisionTrace + Outcome data.

Queries autodiag_episodic to find (DTC, vehicle_class) clusters that have
accumulated MIN_EVIDENCE outcomes.  Emits ReflectionProposal dicts consumed
by the Curator (Phase 3).

Rule: never run on fewer than MIN_EVIDENCE outcomes per pattern.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from backend.knowledge_graph.age_client import AsyncAGEClient

logger = logging.getLogger("autodiag.knowledge_graph.reflector")

MIN_EVIDENCE = 3  # minimum outcomes per pattern before reflecting
_EPISODIC = "autodiag_episodic"
_PROCEDURAL = "autodiag_procedural"


@dataclass
class ReflectionProposal:
    """A proposed change derived from pattern analysis.

    Attributes:
        proposal_id: Unique ID (``"prop-<12hex>"``).
        dtc_pattern: DTC code that anchors the pattern, e.g. ``"P0301"``.
        vehicle_class: ``"{make}/{model}"`` string, e.g. ``"Toyota/Corolla"``.
        evidence_count: Total outcomes observed for this pattern.
        confirmation_rate: Fraction of outcomes that were 'confirmed'.
        denial_rate: Fraction of outcomes that were 'denied'.
        supporting_trace_ids: IDs of the traces that contributed.
        proposed_change: Human-readable description of the suggested change.
        created_at: Unix timestamp of proposal creation.
    """

    proposal_id: str
    dtc_pattern: str
    vehicle_class: str
    evidence_count: int
    confirmation_rate: float
    denial_rate: float
    supporting_trace_ids: list[str]
    proposed_change: str
    created_at: float = field(default_factory=time.time)


async def query_patterns(age_client: AsyncAGEClient) -> list[dict[str, Any]]:
    """Query episodic graph for (DTC, vehicle_class) outcome clusters.

    Returns only patterns with evidence_count >= MIN_EVIDENCE.

    Each returned dict has keys:
        dtc_code, vehicle_class, evidence_count,
        confirmed (int), denied (int), trace_ids (list[str]).

    Args:
        age_client: Open AsyncAGEClient connected to the episodic graph.

    Returns:
        List of pattern dicts filtered to those with sufficient evidence.
    """
    rows = await age_client.execute_cypher(
        graph=_EPISODIC,
        query="""
            MATCH (t:DecisionTrace)-[:RELATED_DTC]->(d:DTC)
            MATCH (t)-[:HAS_OUTCOME]->(o:Outcome)
            WITH d, t,
                 CASE
                   WHEN o.status IN ['confirmed', 'success'] THEN 'confirmed'
                   WHEN o.status IN ['denied', 'failed'] THEN 'denied'
                   WHEN o.status = 'partial' THEN 'partial'
                   ELSE null
                 END AS normalized_status
            WHERE normalized_status IS NOT NULL
            RETURN d.code                             AS dtc_code,
                   t.vehicle_class                   AS vehicle_class,
                   count(normalized_status)          AS evidence_count,
                   count(CASE WHEN normalized_status = 'confirmed' THEN 1 END) AS confirmed,
                   count(CASE WHEN normalized_status = 'denied'    THEN 1 END) AS denied,
                   collect(DISTINCT t.id)            AS trace_ids
        """,
        columns=["dtc_code", "vehicle_class", "evidence_count", "confirmed", "denied", "trace_ids"],
    )
    return [r for r in rows if int(r.get("evidence_count") or 0) >= MIN_EVIDENCE]


def build_proposal(pattern: dict[str, Any]) -> ReflectionProposal:
    """Convert a query_patterns row into a ReflectionProposal.

    Args:
        pattern: Dict from query_patterns() with dtc_code, vehicle_class,
                 evidence_count, confirmed, denied, trace_ids.

    Returns:
        ReflectionProposal describing the suggested edge weight direction.
    """
    evidence_count = int(pattern["evidence_count"])
    confirmed = int(pattern.get("confirmed") or 0)
    denied = int(pattern.get("denied") or 0)
    conf_rate = confirmed / evidence_count if evidence_count else 0.0
    denial_rate = denied / evidence_count if evidence_count else 0.0

    if conf_rate >= 0.6:
        direction = f"Reinforce CAUSED_BY weight for DTC {pattern['dtc_code']} (increase toward 1.0)"
    elif denial_rate >= 0.6:
        direction = f"Reduce CAUSED_BY weight for DTC {pattern['dtc_code']} (decrease toward 0.0)"
    else:
        direction = (
            f"Mixed evidence for DTC {pattern['dtc_code']} "
            f"(conf={conf_rate:.0%} deny={denial_rate:.0%}): review manually"
        )

    return ReflectionProposal(
        proposal_id=f"prop-{uuid.uuid4().hex[:12]}",
        dtc_pattern=str(pattern["dtc_code"]),
        vehicle_class=str(pattern.get("vehicle_class") or "unknown"),
        evidence_count=evidence_count,
        confirmation_rate=conf_rate,
        denial_rate=denial_rate,
        supporting_trace_ids=list(pattern.get("trace_ids") or []),
        proposed_change=direction,
        created_at=time.time(),
    )


async def run_reflection(age_client: AsyncAGEClient) -> list[ReflectionProposal]:
    """Full reflector run: query patterns → build proposals → persist to procedural.

    Persists each proposal as a (:PendingProposal) node in autodiag_procedural.
    The Curator reads these nodes in the next phase.

    Args:
        age_client: Open AsyncAGEClient.

    Returns:
        List of ReflectionProposal objects emitted this run.
    """
    patterns = await query_patterns(age_client)
    proposals: list[ReflectionProposal] = []

    for pattern in patterns:
        proposal = build_proposal(pattern)
        proposals.append(proposal)

        await age_client.execute_cypher(
            graph=_PROCEDURAL,
            query="""
                CREATE (:PendingProposal {
                    id:                  $id,
                    dtc_pattern:         $dtc_pattern,
                    vehicle_class:       $vehicle_class,
                    evidence_count:      $evidence_count,
                    confirmation_rate:   $confirmation_rate,
                    denial_rate:         $denial_rate,
                    supporting_trace_ids: $trace_ids,
                    proposed_change:     $proposed_change,
                    created_at:          $created_at,
                    status:              'pending'
                })
            """,
            params={
                "id": proposal.proposal_id,
                "dtc_pattern": proposal.dtc_pattern,
                "vehicle_class": proposal.vehicle_class,
                "evidence_count": proposal.evidence_count,
                "confirmation_rate": proposal.confirmation_rate,
                "denial_rate": proposal.denial_rate,
                "trace_ids": json.dumps(proposal.supporting_trace_ids),
                "proposed_change": proposal.proposed_change,
                "created_at": proposal.created_at,
            },
        )
        logger.info(
            "ReflectionProposal emitted: %s pattern=%s vehicle=%s evidence=%d",
            proposal.proposal_id,
            proposal.dtc_pattern,
            proposal.vehicle_class,
            proposal.evidence_count,
        )

    return proposals
