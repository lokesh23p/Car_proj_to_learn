"""Hybrid GraphRAG precedent retrieval for AutoDiag episodic graph."""
from __future__ import annotations
import math
import time
from typing import Any

from backend.knowledge_graph.age_client import AsyncAGEClient

_EPISODIC = "autodiag_episodic"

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


async def expand_traces(
    age_client: AsyncAGEClient,
    trace_ids: list[str],
) -> list[dict[str, Any]]:
    """1-hop AGE expand for a batch of trace IDs.

    Returns list of dicts with keys:
        trace_id, dtc_codes (list), part_uid (str|None),
        outcome_status (str|None), timestamp (float).
    """
    if not trace_ids:
        return []

    rows = await age_client.execute_cypher(
        graph=_EPISODIC,
        query="""
            UNWIND $ids AS tid
            MATCH (t:DecisionTrace {id: tid})
            OPTIONAL MATCH (t)-[:RELATED_DTC]->(d:DTC)
            OPTIONAL MATCH (t)-[:AFFECTS]->(c:Component)
            OPTIONAL MATCH (t)-[:HAS_OUTCOME]->(o:Outcome)
            RETURN t.id        AS trace_id,
                   t.timestamp AS timestamp,
                   collect(DISTINCT d.code)       AS dtc_codes,
                   c.part_uid                     AS part_uid,
                   o.status                       AS outcome_status
        """,
        params={"ids": trace_ids},
        columns=["trace_id", "timestamp", "dtc_codes", "part_uid", "outcome_status"],
    )
    return rows
