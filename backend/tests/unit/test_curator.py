from backend.knowledge_graph.curator import CuratorVerdict
import pytest
from unittest.mock import AsyncMock

from backend.knowledge_graph.reflector import MIN_EVIDENCE


def test_curator_verdict_approved():
    v = CuratorVerdict(
        proposal_id="prop-abc",
        approved=True,
        failed_gate=None,
        reason="All 5 gates passed",
        supporting_trace_ids=["t1", "t2", "t3"],
    )
    assert v.approved is True
    assert v.failed_gate is None


def test_curator_verdict_rejected():
    v = CuratorVerdict(
        proposal_id="prop-abc",
        approved=False,
        failed_gate=2,
        reason="Gate 2 failed: confidence calibration did not improve",
        supporting_trace_ids=["t1", "t2", "t3"],
    )
    assert v.approved is False
    assert v.failed_gate == 2


@pytest.mark.asyncio
async def test_gate1_passes_for_known_dtc():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = [{"count": 1}]
    from backend.knowledge_graph.curator import gate1_semantic_equivalence

    passed, reason = await gate1_semantic_equivalence(mock_client, "P0301")
    assert passed is True


@pytest.mark.asyncio
async def test_gate1_fails_for_unknown_dtc():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = [{"count": 0}]
    from backend.knowledge_graph.curator import gate1_semantic_equivalence

    passed, reason = await gate1_semantic_equivalence(mock_client, "P9999")
    assert passed is False
    assert "unknown" in reason.lower() or "not found" in reason.lower()


@pytest.mark.asyncio
async def test_gate2_passes_when_confirmation_rate_beats_edge_weight():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = [{"weight": 0.5}]
    from backend.knowledge_graph.curator import gate2_confidence_calibration

    passed, reason = await gate2_confidence_calibration(mock_client, "P0301", confirmation_rate=0.75)
    assert passed is True


@pytest.mark.asyncio
async def test_gate2_fails_when_no_improvement():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = [{"weight": 0.9}]
    from backend.knowledge_graph.curator import gate2_confidence_calibration

    passed, reason = await gate2_confidence_calibration(mock_client, "P0301", confirmation_rate=0.6)
    assert passed is False


def test_gate3_passes_for_non_safety_dtc():
    from backend.knowledge_graph.curator import gate3_no_safety_regression

    passed, reason = gate3_no_safety_regression(dtc_code="P1234", denial_rate=0.9)
    assert passed is True


def test_gate3_fails_for_safety_dtc_with_high_denial():
    from backend.knowledge_graph.curator import gate3_no_safety_regression

    passed, reason = gate3_no_safety_regression(dtc_code="P0301", denial_rate=0.8)
    assert passed is False
    assert "safety" in reason.lower()


def test_gate4_passes_within_budget():
    from backend.knowledge_graph.curator import gate4_cost_budget

    passed, reason = gate4_cost_budget(evidence_count=500)
    assert passed is True


def test_gate4_fails_above_ceiling():
    from backend.knowledge_graph.curator import gate4_cost_budget, _MAX_EVIDENCE_BUDGET

    passed, reason = gate4_cost_budget(evidence_count=_MAX_EVIDENCE_BUDGET + 1)
    assert passed is False


def test_gate5_passes_with_enough_traces():
    from backend.knowledge_graph.curator import gate5_trace_citations

    passed, reason = gate5_trace_citations(["t1", "t2", "t3"])
    assert passed is True


def test_gate5_fails_with_too_few_traces():
    from backend.knowledge_graph.curator import gate5_trace_citations

    passed, reason = gate5_trace_citations(["t1", "t2"])
    assert passed is False
    assert str(MIN_EVIDENCE) in reason


@pytest.mark.asyncio
async def test_evaluate_proposal_all_gates_pass():
    mock_client = AsyncMock()
    mock_client.execute_cypher.side_effect = [
        [{"count": 1}],
        [{"weight": 0.4}],
    ]
    from backend.knowledge_graph.curator import evaluate_proposal
    from backend.knowledge_graph.reflector import ReflectionProposal

    proposal = ReflectionProposal(
        proposal_id="prop-x",
        dtc_pattern="P0301",
        vehicle_class="Toyota/Corolla",
        evidence_count=5,
        confirmation_rate=0.8,
        denial_rate=0.2,
        supporting_trace_ids=["t1", "t2", "t3", "t4", "t5"],
        proposed_change="Increase weight",
    )
    verdict = await evaluate_proposal(mock_client, proposal)
    assert verdict.approved is True
    assert verdict.failed_gate is None


@pytest.mark.asyncio
async def test_evaluate_proposal_fails_gate1():
    mock_client = AsyncMock()
    mock_client.execute_cypher.return_value = [{"count": 0}]
    from backend.knowledge_graph.curator import evaluate_proposal
    from backend.knowledge_graph.reflector import ReflectionProposal

    proposal = ReflectionProposal(
        proposal_id="prop-y",
        dtc_pattern="P9999",
        vehicle_class="Ford/Focus",
        evidence_count=5,
        confirmation_rate=0.8,
        denial_rate=0.1,
        supporting_trace_ids=["t1", "t2", "t3"],
        proposed_change="Increase weight",
    )
    verdict = await evaluate_proposal(mock_client, proposal)
    assert verdict.approved is False
    assert verdict.failed_gate == 1


@pytest.mark.asyncio
async def test_run_curation_processes_pending_proposals():
    mock_client = AsyncMock()
    mock_client.execute_cypher.side_effect = [
        [
            {
                "id": "prop-1",
                "dtc_pattern": "P0301",
                "vehicle_class": "Toyota/Corolla",
                "evidence_count": 5,
                "confirmation_rate": 0.8,
                "denial_rate": 0.2,
                "supporting_trace_ids": '["t1","t2","t3"]',
                "proposed_change": "Increase weight",
            }
        ],
        [{"count": 1}],
        [{"weight": 0.4}],
        [],
    ]
    from backend.knowledge_graph.curator import run_curation

    verdicts = await run_curation(mock_client)
    assert len(verdicts) == 1
    assert verdicts[0].approved is True
