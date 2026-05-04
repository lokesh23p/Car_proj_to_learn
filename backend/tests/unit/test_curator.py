from backend.knowledge_graph.curator import CuratorVerdict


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
