from backend.knowledge_graph.precedent_retrieval import score_candidate


def test_score_all_weights_sum_to_one():
    # max score: semantic=1.0, entity=1.0, policy confirmed, recency=0 days old
    s = score_candidate(semantic_sim=1.0, entity_overlap=1.0, policy_score=1.0, recency_days=0)
    assert abs(s - 1.0) < 1e-6


def test_score_zero_inputs():
    s = score_candidate(semantic_sim=0.0, entity_overlap=0.0, policy_score=0.0, recency_days=365)
    assert s < 0.1  # recency decay pulls it near zero but not exactly


def test_score_weights():
    # semantic dominates (0.6 weight)
    high = score_candidate(semantic_sim=1.0, entity_overlap=0.0, policy_score=0.0, recency_days=0)
    low  = score_candidate(semantic_sim=0.0, entity_overlap=1.0, policy_score=0.0, recency_days=0)
    assert high > low


import pytest
from unittest.mock import AsyncMock, MagicMock


@pytest.mark.asyncio
async def test_expand_traces_returns_neighbours():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = [
        {"trace_id": "trace-abc", "dtc_codes": ["P0301"], "part_uid": "ENG.SPARK.CYL1",
         "outcome_status": "confirmed", "timestamp": 1700000000.0}
    ]
    from backend.knowledge_graph.precedent_retrieval import expand_traces
    results = await expand_traces(mock_client, ["trace-abc"])
    assert len(results) == 1
    assert results[0]["trace_id"] == "trace-abc"
    assert results[0]["outcome_status"] == "confirmed"


@pytest.mark.asyncio
async def test_expand_traces_empty_ids():
    mock_client = AsyncMock()
    from backend.knowledge_graph.precedent_retrieval import expand_traces
    results = await expand_traces(mock_client, [])
    assert results == []
    mock_client.execute_cypher.assert_not_called()


from unittest.mock import patch
import time


@pytest.mark.asyncio
async def test_retrieve_precedents_returns_top5():
    mock_age = AsyncMock()
    mock_qdrant = AsyncMock()

    # Qdrant returns 6 hit IDs, expand returns 6 rows
    mock_qdrant.search.return_value = [
        MagicMock(payload={"trace_id": f"trace-{i}"}, score=0.9 - i * 0.1)
        for i in range(6)
    ]
    now = time.time()
    mock_age.execute_cypher.return_value = [
        {"trace_id": f"trace-{i}", "timestamp": now - i * 86400,
         "dtc_codes": ["P0301"], "part_uid": "ENG.SPARK.CYL1", "outcome_status": "confirmed"}
        for i in range(6)
    ]

    from backend.knowledge_graph.precedent_retrieval import retrieve_precedents
    with patch("backend.knowledge_graph.precedent_retrieval._embed_query", return_value=[0.1] * 768):
        results = await retrieve_precedents(
            age_client=mock_age,
            qdrant_client=mock_qdrant,
            dtc_codes=["P0301"],
            part_uid="ENG.SPARK.CYL1",
            query_text="misfire cylinder 1",
            collection="decision_traces",
            top_k=5,
        )

    assert len(results) <= 5
    # First result should be highest scored
    assert results[0]["score"] >= results[-1]["score"]
