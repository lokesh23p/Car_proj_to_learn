"""Unit tests for backend.core.ace_scheduler."""
from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.core.ace_scheduler import ACEScheduler
from backend.knowledge_graph.curator import CuratorVerdict
from backend.knowledge_graph.reflector import ReflectionProposal


def _make_scheduler(batch_threshold: int = 3) -> ACEScheduler:
    scheduler = ACEScheduler()
    scheduler._age_client = MagicMock()
    scheduler._batch_threshold = batch_threshold
    return scheduler


def _fake_proposals(count: int = 2) -> list[ReflectionProposal]:
    return [
        ReflectionProposal(
            proposal_id=f"prop-{i:012x}",
            dtc_pattern="P0301",
            vehicle_class="Toyota/Corolla",
            evidence_count=5,
            confirmation_rate=0.8,
            denial_rate=0.1,
            supporting_trace_ids=["trace-1", "trace-2", "trace-3"],
            proposed_change="Reinforce CAUSED_BY weight",
            created_at=time.time(),
        )
        for i in range(count)
    ]


def _fake_verdicts() -> list[CuratorVerdict]:
    return [
        CuratorVerdict(
            proposal_id="prop-approved",
            approved=True,
            failed_gate=None,
            reason="All 5 gates passed",
            supporting_trace_ids=["trace-1", "trace-2", "trace-3"],
        ),
        CuratorVerdict(
            proposal_id="prop-rejected",
            approved=False,
            failed_gate=2,
            reason="Gate 2 failed",
            supporting_trace_ids=["trace-4", "trace-5", "trace-6"],
        ),
    ]


def test_record_outcome_noop_when_not_started() -> None:
    scheduler = ACEScheduler()

    scheduler.record_outcome()

    assert scheduler.get_status().outcome_counter == 0


@pytest.mark.asyncio
async def test_stop_clears_age_client() -> None:
    scheduler = _make_scheduler()

    await scheduler.stop()

    assert scheduler._age_client is None


def test_batch_trigger_does_not_fire_below_threshold() -> None:
    scheduler = _make_scheduler(batch_threshold=3)

    scheduler.record_outcome()
    scheduler.record_outcome()

    assert scheduler.get_status().outcome_counter == 2
    assert scheduler.get_status().last_status == "idle"


@pytest.mark.asyncio
async def test_batch_trigger_fires_at_threshold() -> None:
    scheduler = _make_scheduler(batch_threshold=3)
    scheduler._status.outcome_counter = 3

    with patch(
        "backend.knowledge_graph.reflector.run_reflection",
        AsyncMock(return_value=_fake_proposals(2)),
    ) as run_reflection:
        status = await scheduler.run_due_once()

    run_reflection.assert_awaited_once()
    assert status.last_status == "ok"
    assert status.last_trigger == "batch"
    assert status.last_proposals_count == 2
    assert status.last_proposal_ids == ["prop-000000000000", "prop-000000000001"]


@pytest.mark.asyncio
async def test_successful_reflection_runs_curation_and_records_metrics() -> None:
    scheduler = _make_scheduler(batch_threshold=3)
    scheduler._status.outcome_counter = 3

    with (
        patch(
            "backend.knowledge_graph.reflector.run_reflection",
            AsyncMock(return_value=_fake_proposals(2)),
        ) as run_reflection,
        patch(
            "backend.knowledge_graph.curator.run_curation",
            AsyncMock(return_value=_fake_verdicts()),
        ) as run_curation,
    ):
        status = await scheduler.run_due_once()

    run_reflection.assert_awaited_once()
    run_curation.assert_awaited_once_with(scheduler._age_client)
    assert status.last_curation_status == "ok"
    assert status.last_curated_count == 2
    assert status.last_curator_approved_count == 1
    assert status.last_curator_rejected_count == 1
    assert status.last_curator_gate_failures == {2: 1}
    assert status.last_curation_error is None


@pytest.mark.asyncio
async def test_reflection_error_skips_curation() -> None:
    scheduler = _make_scheduler()

    with (
        patch(
            "backend.knowledge_graph.reflector.run_reflection",
            AsyncMock(side_effect=RuntimeError("AGE down")),
        ),
        patch(
            "backend.knowledge_graph.curator.run_curation",
            AsyncMock(return_value=_fake_verdicts()),
        ) as run_curation,
    ):
        status = await scheduler.run_now("manual")

    run_curation.assert_not_awaited()
    assert status.last_status == "error"
    assert status.last_curation_status == "idle"


@pytest.mark.asyncio
async def test_counter_resets_after_reflection() -> None:
    scheduler = _make_scheduler(batch_threshold=3)
    scheduler._status.outcome_counter = 5

    with patch(
        "backend.knowledge_graph.reflector.run_reflection",
        AsyncMock(return_value=_fake_proposals(1)),
    ):
        await scheduler.run_now("batch")

    assert scheduler.get_status().outcome_counter == 0


@pytest.mark.asyncio
async def test_timer_does_not_fire_before_interval() -> None:
    scheduler = _make_scheduler()
    scheduler._interval_seconds = 3600
    scheduler._status.last_run_at = time.time() - 60

    with patch(
        "backend.knowledge_graph.reflector.run_reflection",
        AsyncMock(return_value=[]),
    ) as run_reflection:
        status = await scheduler.run_due_once()

    run_reflection.assert_not_awaited()
    assert status.last_status == "idle"


@pytest.mark.asyncio
async def test_timer_trigger_fires_when_interval_elapsed() -> None:
    scheduler = _make_scheduler()
    scheduler._interval_seconds = 3600
    scheduler._status.last_run_at = time.time() - 7200

    with patch(
        "backend.knowledge_graph.reflector.run_reflection",
        AsyncMock(return_value=_fake_proposals(1)),
    ) as run_reflection:
        status = await scheduler.run_due_once()

    run_reflection.assert_awaited_once()
    assert status.last_status == "ok"
    assert status.last_trigger == "timer"


@pytest.mark.asyncio
async def test_lock_prevents_concurrent_runs() -> None:
    scheduler = _make_scheduler()
    entered = asyncio.Event()

    async def slow_reflection(_client: object) -> list[ReflectionProposal]:
        entered.set()
        await asyncio.sleep(10)
        return []

    with patch("backend.knowledge_graph.reflector.run_reflection", slow_reflection):
        first = asyncio.create_task(scheduler.run_now("manual"))
        await entered.wait()
        status = await scheduler.run_now("manual")

    assert status.last_status == "already_running"
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first


@pytest.mark.asyncio
async def test_manual_trigger_returns_structured_response() -> None:
    scheduler = _make_scheduler()
    proposals = _fake_proposals(3)

    with patch(
        "backend.knowledge_graph.reflector.run_reflection",
        AsyncMock(return_value=proposals),
    ):
        status = await scheduler.run_now("manual")

    assert status.last_status == "ok"
    assert status.last_trigger == "manual"
    assert status.last_proposals_count == 3
    assert status.last_proposal_ids == [p.proposal_id for p in proposals]
    assert status.last_error is None


@pytest.mark.asyncio
async def test_age_unavailable_returns_error_payload() -> None:
    scheduler = ACEScheduler()

    status = await scheduler.run_now("manual")

    assert status.last_status == "error"
    assert status.last_error == "AGE client not available"


@pytest.mark.asyncio
async def test_reflection_error_is_recorded_without_crashing() -> None:
    scheduler = _make_scheduler()

    with patch(
        "backend.knowledge_graph.reflector.run_reflection",
        AsyncMock(side_effect=RuntimeError("AGE down")),
    ):
        status = await scheduler.run_now("manual")

    assert status.last_status == "error"
    assert "AGE down" in (status.last_error or "")
