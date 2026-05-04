# backend/tests/unit/test_reflector.py
from backend.knowledge_graph.reflector import ReflectionProposal


def test_reflection_proposal_fields():
    p = ReflectionProposal(
        proposal_id="prop-abc",
        dtc_pattern="P0301",
        vehicle_class="Toyota/Corolla",
        evidence_count=4,
        confirmation_rate=0.75,
        denial_rate=0.25,
        supporting_trace_ids=["trace-1", "trace-2", "trace-3", "trace-4"],
        proposed_change="Increase CAUSED_BY weight for ENG.SPARK.CYL1 above 0.8",
        created_at=1700000000.0,
    )
    assert p.evidence_count == 4
    assert p.confirmation_rate + p.denial_rate <= 1.0 + 1e-6


def test_reflection_proposal_insufficient_evidence():
    from backend.knowledge_graph.reflector import MIN_EVIDENCE
    assert MIN_EVIDENCE == 3


import pytest
from unittest.mock import AsyncMock


@pytest.mark.asyncio
async def test_query_patterns_groups_by_dtc_vehicle():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = [
        {"dtc_code": "P0301", "vehicle_class": "Toyota/Corolla",
         "evidence_count": 4, "confirmed": 3, "denied": 1,
         "trace_ids": ["trace-1", "trace-2", "trace-3", "trace-4"]},
    ]
    from backend.knowledge_graph.reflector import query_patterns
    patterns = await query_patterns(mock_client)
    assert len(patterns) == 1
    assert patterns[0]["dtc_code"] == "P0301"
    assert patterns[0]["evidence_count"] == 4


@pytest.mark.asyncio
async def test_query_patterns_filters_below_min_evidence():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = [
        {"dtc_code": "P0420", "vehicle_class": "Honda/Civic",
         "evidence_count": 2, "confirmed": 1, "denied": 1,
         "trace_ids": ["trace-a", "trace-b"]},
    ]
    from backend.knowledge_graph.reflector import query_patterns
    patterns = await query_patterns(mock_client)
    assert patterns == []  # below MIN_EVIDENCE=3, filtered out
