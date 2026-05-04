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
