# backend/tests/unit/test_reflector.py
import pytest
from unittest.mock import AsyncMock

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


def test_build_proposal_confirmation_dominated():
    from backend.knowledge_graph.reflector import MIN_EVIDENCE, build_proposal

    pattern = {
        "dtc_code": "P0301",
        "vehicle_class": "Toyota/Corolla",
        "evidence_count": 5,
        "confirmed": 4,
        "denied": 1,
        "trace_ids": ["t1", "t2", "t3", "t4", "t5"],
    }
    proposal = build_proposal(pattern)
    assert proposal.confirmation_rate == pytest.approx(0.8)
    assert proposal.denial_rate == pytest.approx(0.2)
    assert "increase" in proposal.proposed_change.lower() or "reinforce" in proposal.proposed_change.lower()
    assert len(proposal.supporting_trace_ids) >= MIN_EVIDENCE


def test_build_proposal_denial_dominated():
    from backend.knowledge_graph.reflector import build_proposal

    pattern = {
        "dtc_code": "P0301",
        "vehicle_class": "Toyota/Corolla",
        "evidence_count": 4,
        "confirmed": 1,
        "denied": 3,
        "trace_ids": ["t1", "t2", "t3", "t4"],
    }
    proposal = build_proposal(pattern)
    assert "decrease" in proposal.proposed_change.lower() or "reduce" in proposal.proposed_change.lower()


@pytest.mark.asyncio
async def test_run_reflection_emits_proposals():
    mock_client = AsyncMock()
    mock_client.execute_cypher.side_effect = [
        [
            {
                "dtc_code": "P0301",
                "vehicle_class": "Toyota/Corolla",
                "evidence_count": 4,
                "confirmed": 3,
                "denied": 1,
                "trace_ids": ["t1", "t2", "t3", "t4"],
            }
        ],
        [],
    ]
    from backend.knowledge_graph.reflector import run_reflection

    proposals = await run_reflection(mock_client)
    assert len(proposals) == 1
    assert proposals[0].dtc_pattern == "P0301"
    assert mock_client.execute_cypher.call_count == 2


@pytest.mark.asyncio
async def test_run_reflection_no_qualifying_patterns():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = []
    from backend.knowledge_graph.reflector import run_reflection

    proposals = await run_reflection(mock_client)
    assert proposals == []
