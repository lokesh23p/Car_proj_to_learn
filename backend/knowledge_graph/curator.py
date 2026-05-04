"""ACE Curator - 5-gate validation of ReflectionProposals.

Gates (all must pass for approval):
    1. Semantic equivalence - proposal DTC is known in semantic graph
    2. Confidence calibration - confirmation_rate improved vs current edge weight
    3. No safety-critical regression - proposal doesn't reduce weight on safety-critical DTC
    4. Cost/latency budget - evidence_count reasonable (heuristic ceiling)
    5. Supporting trace count - at least MIN_EVIDENCE trace IDs cited

Writes verdict back to PendingProposal node in autodiag_procedural.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from backend.knowledge_graph.age_client import AsyncAGEClient
from backend.knowledge_graph.reflector import MIN_EVIDENCE, ReflectionProposal

logger = logging.getLogger("autodiag.knowledge_graph.curator")

_SEMANTIC = "autodiag_semantic"
_PROCEDURAL = "autodiag_procedural"
_MAX_EVIDENCE_BUDGET = 10_000

_SAFETY_CRITICAL_DTCS = frozenset(
    {
        "P0171",
        "P0172",
        "P0300",
        "P0301",
        "P0302",
        "P0303",
        "P0304",
        "P0420",
        "P0430",
        "B0001",
        "B0002",
        "C0035",
        "C0040",
    }
)


@dataclass
class CuratorVerdict:
    """Result of the 5-gate Curator validation."""

    proposal_id: str
    approved: bool
    failed_gate: int | None
    reason: str
    supporting_trace_ids: list[str]
    created_at: float = field(default_factory=time.time)


async def gate1_semantic_equivalence(
    age_client: AsyncAGEClient,
    dtc_code: str,
) -> tuple[bool, str]:
    """Gate 1: DTC must exist in semantic graph."""
    rows = await age_client.execute_cypher(
        graph=_SEMANTIC,
        query="MATCH (d:DTC {code: $code}) RETURN count(d) AS count",
        params={"code": dtc_code},
        columns=["count"],
    )
    count = int(rows[0]["count"] if rows else 0)
    if count > 0:
        return True, f"DTC {dtc_code} found in semantic graph"
    return False, f"Gate 1 failed: DTC {dtc_code} not found in semantic graph"


async def gate2_confidence_calibration(
    age_client: AsyncAGEClient,
    dtc_code: str,
    confirmation_rate: float,
) -> tuple[bool, str]:
    """Gate 2: proposal confirmation_rate must exceed the current edge weight."""
    rows = await age_client.execute_cypher(
        graph=_SEMANTIC,
        query="""
            MATCH (d:DTC {code: $code})-[r:CAUSED_BY]->()
            RETURN r.weight AS weight ORDER BY r.weight DESC LIMIT 1
        """,
        params={"code": dtc_code},
        columns=["weight"],
    )
    if not rows:
        return True, "No existing edge found - new evidence is always an improvement"

    current_weight = float(rows[0]["weight"] or 0.5)
    if confirmation_rate > current_weight:
        return True, f"Confirmation rate {confirmation_rate:.2f} > current weight {current_weight:.2f}"
    return False, (
        f"Gate 2 failed: confirmation_rate {confirmation_rate:.2f} "
        f"does not improve on current weight {current_weight:.2f}"
    )


def gate3_no_safety_regression(
    dtc_code: str,
    denial_rate: float,
) -> tuple[bool, str]:
    """Gate 3: safety-critical DTCs must not have proposals to decrease weight."""
    if dtc_code in _SAFETY_CRITICAL_DTCS and denial_rate >= 0.6:
        return False, (
            f"Gate 3 failed: {dtc_code} is safety-critical and denial_rate "
            f"{denial_rate:.2f} would reduce weight - requires manual review"
        )
    return True, f"No safety regression detected for {dtc_code}"


def gate4_cost_budget(evidence_count: int) -> tuple[bool, str]:
    """Gate 4: evidence_count must be within sanity ceiling."""
    if evidence_count <= _MAX_EVIDENCE_BUDGET:
        return True, f"evidence_count {evidence_count} within budget"
    return False, (
        f"Gate 4 failed: evidence_count {evidence_count} "
        f"exceeds ceiling {_MAX_EVIDENCE_BUDGET}"
    )


def gate5_trace_citations(trace_ids: list[str]) -> tuple[bool, str]:
    """Gate 5: at least MIN_EVIDENCE supporting trace IDs must be cited."""
    if len(trace_ids) >= MIN_EVIDENCE:
        return True, f"{len(trace_ids)} supporting traces cited"
    return False, (
        f"Gate 5 failed: only {len(trace_ids)} supporting traces, "
        f"need at least {MIN_EVIDENCE}"
    )


async def evaluate_proposal(
    age_client: AsyncAGEClient,
    proposal: Any,
) -> CuratorVerdict:
    """Run all 5 gates against a proposal, failing fast on first rejection."""
    passed, reason = await gate1_semantic_equivalence(age_client, proposal.dtc_pattern)
    if not passed:
        return CuratorVerdict(
            proposal_id=proposal.proposal_id,
            approved=False,
            failed_gate=1,
            reason=reason,
            supporting_trace_ids=proposal.supporting_trace_ids,
        )

    passed, reason = await gate2_confidence_calibration(
        age_client,
        proposal.dtc_pattern,
        proposal.confirmation_rate,
    )
    if not passed:
        return CuratorVerdict(
            proposal_id=proposal.proposal_id,
            approved=False,
            failed_gate=2,
            reason=reason,
            supporting_trace_ids=proposal.supporting_trace_ids,
        )

    passed, reason = gate3_no_safety_regression(proposal.dtc_pattern, proposal.denial_rate)
    if not passed:
        return CuratorVerdict(
            proposal_id=proposal.proposal_id,
            approved=False,
            failed_gate=3,
            reason=reason,
            supporting_trace_ids=proposal.supporting_trace_ids,
        )

    passed, reason = gate4_cost_budget(proposal.evidence_count)
    if not passed:
        return CuratorVerdict(
            proposal_id=proposal.proposal_id,
            approved=False,
            failed_gate=4,
            reason=reason,
            supporting_trace_ids=proposal.supporting_trace_ids,
        )

    passed, reason = gate5_trace_citations(proposal.supporting_trace_ids)
    if not passed:
        return CuratorVerdict(
            proposal_id=proposal.proposal_id,
            approved=False,
            failed_gate=5,
            reason=reason,
            supporting_trace_ids=proposal.supporting_trace_ids,
        )

    return CuratorVerdict(
        proposal_id=proposal.proposal_id,
        approved=True,
        failed_gate=None,
        reason="All 5 gates passed",
        supporting_trace_ids=proposal.supporting_trace_ids,
    )


def _parse_trace_ids(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    return []


async def run_curation(age_client: AsyncAGEClient) -> list[CuratorVerdict]:
    """Fetch all PendingProposal nodes, evaluate each, and persist verdicts."""
    rows = await age_client.execute_cypher(
        graph=_PROCEDURAL,
        query="""
            MATCH (p:PendingProposal {status: 'pending'})
            RETURN p.id                   AS id,
                   p.dtc_pattern          AS dtc_pattern,
                   p.vehicle_class        AS vehicle_class,
                   p.evidence_count       AS evidence_count,
                   p.confirmation_rate    AS confirmation_rate,
                   p.denial_rate          AS denial_rate,
                   p.supporting_trace_ids AS supporting_trace_ids,
                   p.proposed_change      AS proposed_change
        """,
        columns=[
            "id",
            "dtc_pattern",
            "vehicle_class",
            "evidence_count",
            "confirmation_rate",
            "denial_rate",
            "supporting_trace_ids",
            "proposed_change",
        ],
    )

    verdicts: list[CuratorVerdict] = []
    for row in rows:
        proposal = ReflectionProposal(
            proposal_id=str(row["id"]),
            dtc_pattern=str(row["dtc_pattern"]),
            vehicle_class=str(row.get("vehicle_class") or "unknown"),
            evidence_count=int(row.get("evidence_count") or 0),
            confirmation_rate=float(row.get("confirmation_rate") or 0.0),
            denial_rate=float(row.get("denial_rate") or 0.0),
            supporting_trace_ids=_parse_trace_ids(row.get("supporting_trace_ids")),
            proposed_change=str(row.get("proposed_change") or ""),
        )
        verdict = await evaluate_proposal(age_client, proposal)
        verdicts.append(verdict)

        new_status = "curator_approved" if verdict.approved else "curator_rejected"
        await age_client.execute_cypher(
            graph=_PROCEDURAL,
            query="""
                MATCH (p:PendingProposal {id: $id})
                SET p.status = $status,
                    p.curator_reason = $reason,
                    p.curator_gate_failed = $gate_failed,
                    p.curator_evaluated_at = $ts
            """,
            params={
                "id": proposal.proposal_id,
                "status": new_status,
                "reason": verdict.reason,
                "gate_failed": verdict.failed_gate,
                "ts": time.time(),
            },
        )
        logger.info(
            "Curator verdict: %s proposal=%s gate_failed=%s",
            new_status,
            proposal.proposal_id,
            verdict.failed_gate,
        )

    return verdicts
