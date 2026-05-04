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

import logging
import time
from dataclasses import dataclass, field

from backend.knowledge_graph.age_client import AsyncAGEClient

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
