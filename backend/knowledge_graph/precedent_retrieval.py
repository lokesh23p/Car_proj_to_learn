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


import logging

logger = logging.getLogger("autodiag.knowledge_graph.precedent_retrieval")

_QDRANT_TOP_K_CANDIDATES = 50


def _embed_query(text: str) -> list[float]:
    """Embed query text with BGE-M3. Lazily loaded to avoid startup cost."""
    from sentence_transformers import SentenceTransformer  # type: ignore
    _model = SentenceTransformer("BAAI/bge-m3")
    return _model.encode(text, normalize_embeddings=True).tolist()


def _policy_score(outcome_status: str | None) -> float:
    if outcome_status == "confirmed":
        return 1.0
    if outcome_status == "partial":
        return 0.5
    return 0.0


def _entity_overlap(
    trace_dtcs: list[str],
    trace_part: str | None,
    query_dtcs: list[str],
    query_part: str | None,
) -> float:
    all_query = set(query_dtcs) | ({query_part} if query_part else set())
    all_trace = set(trace_dtcs) | ({trace_part} if trace_part else set())
    if not all_query:
        return 0.0
    return len(all_query & all_trace) / len(all_query)


async def retrieve_precedents(
    *,
    age_client: AsyncAGEClient,
    qdrant_client: Any,
    dtc_codes: list[str],
    part_uid: str | None,
    query_text: str,
    collection: str,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Return up to *top_k* past DecisionTraces most relevant to the current context.

    Pipeline:
        1. embed(query_text) → BGE-M3 dense vector
        2. qdrant.search(top_k=50) → candidate trace IDs
        3. expand_traces() → 1-hop AGE neighbours
        4. score each candidate with score_candidate()
        5. return top_k sorted by score DESC

    Args:
        age_client: Open AsyncAGEClient.
        qdrant_client: AsyncQdrantClient (or compatible mock).
        dtc_codes: Active DTC codes for entity overlap.
        part_uid: Root-cause part UID for entity overlap (may be None).
        query_text: Free-text query for dense embedding.
        collection: Qdrant collection name for DecisionTrace vectors.
        top_k: Maximum number of results to return.

    Returns:
        List of dicts: {trace_id, score, outcome_status, dtc_codes, part_uid, timestamp}
    """
    vector = _embed_query(query_text)

    hits = await qdrant_client.search(
        collection_name=collection,
        query_vector=vector,
        limit=_QDRANT_TOP_K_CANDIDATES,
        with_payload=True,
    )
    candidate_ids = [h.payload.get("trace_id") for h in hits if h.payload.get("trace_id")]
    semantic_scores = {h.payload.get("trace_id"): h.score for h in hits}

    if not candidate_ids:
        return []

    neighbours = await expand_traces(age_client, candidate_ids)

    now = time.time()
    scored: list[dict[str, Any]] = []
    for row in neighbours:
        tid = row["trace_id"]
        age_days = (now - float(row.get("timestamp") or now)) / 86400
        s = score_candidate(
            semantic_sim=float(semantic_scores.get(tid, 0.0)),
            entity_overlap=_entity_overlap(
                row.get("dtc_codes") or [],
                row.get("part_uid"),
                dtc_codes,
                part_uid,
            ),
            policy_score=_policy_score(row.get("outcome_status")),
            recency_days=max(0.0, age_days),
        )
        scored.append({**row, "score": s})

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]
