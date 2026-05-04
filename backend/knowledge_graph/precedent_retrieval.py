"""Hybrid GraphRAG precedent retrieval for AutoDiag episodic graph."""
from __future__ import annotations
import math

# Scoring weights — keep as named constants, never inline
_W_SEMANTIC   = 0.6
_W_ENTITY     = 0.2
_W_POLICY     = 0.1
_W_RECENCY    = 0.1
_RECENCY_HALF_LIFE_DAYS = 365.0


def score_candidate(
    *,
    semantic_sim: float,
    entity_overlap: float,
    policy_score: float,
    recency_days: float,
) -> float:
    """Compute composite relevance score for a candidate DecisionTrace.

    Args:
        semantic_sim: Cosine similarity [0,1] from Qdrant vector search.
        entity_overlap: Fraction of shared DTC codes / part_uids [0,1].
        policy_score: 1.0 if trace outcome is 'confirmed', 0.5 'partial', 0.0 'denied'.
        recency_days: Age of trace in calendar days (0 = today).

    Returns:
        Composite score in [0, 1].
    """
    recency = math.exp(-recency_days / _RECENCY_HALF_LIFE_DAYS)
    return (
        _W_SEMANTIC * semantic_sim
        + _W_ENTITY  * entity_overlap
        + _W_POLICY  * policy_score
        + _W_RECENCY * recency
    )
