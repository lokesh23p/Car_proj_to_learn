"""Unit tests for ACE reflection debug routes."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException


@pytest.mark.asyncio
async def test_debug_run_reflection_returns_scheduler_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.core.ace_scheduler import ReflectionStatus
    from backend import main

    scheduler = MagicMock()
    scheduler._age_client = MagicMock()
    scheduler.run_now = AsyncMock(
        return_value=ReflectionStatus(
            last_run_at=123.0,
            last_trigger="manual",
            last_proposals_count=2,
            last_proposal_ids=["prop-1", "prop-2"],
            last_status="ok",
            last_error=None,
            outcome_counter=0,
        )
    )
    monkeypatch.setattr(main, "get_ace_scheduler", MagicMock(return_value=scheduler))

    payload = await main.debug_run_reflection()

    scheduler.run_now.assert_awaited_once_with("manual")
    assert payload == {
        "trigger": "manual",
        "status": "ok",
        "proposals_count": 2,
        "proposal_ids": ["prop-1", "prop-2"],
        "error": None,
    }


@pytest.mark.asyncio
async def test_debug_run_reflection_returns_503_when_age_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend import main

    scheduler = MagicMock()
    scheduler._age_client = None
    monkeypatch.setattr(main, "get_ace_scheduler", MagicMock(return_value=scheduler))

    with pytest.raises(HTTPException) as exc_info:
        await main.debug_run_reflection()

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == {
        "status": "error",
        "error": "AGE client not available",
    }


@pytest.mark.asyncio
async def test_debug_reflection_status_returns_status_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.core.ace_scheduler import ReflectionStatus
    from backend import main

    scheduler = MagicMock()
    scheduler.get_status.return_value = ReflectionStatus(
        last_run_at=123.0,
        last_trigger="batch",
        last_proposals_count=1,
        last_proposal_ids=["prop-1"],
        last_status="ok",
        last_error=None,
        outcome_counter=4,
        last_curation_status="ok",
        last_curated_count=3,
        last_curator_approved_count=2,
        last_curator_rejected_count=1,
        last_curator_gate_failures={2: 1},
        last_curation_error=None,
    )
    monkeypatch.setattr(main, "get_ace_scheduler", MagicMock(return_value=scheduler))

    assert await main.debug_reflection_status() == {
        "last_run_at": 123.0,
        "last_trigger": "batch",
        "last_proposals_count": 1,
        "last_proposal_ids": ["prop-1"],
        "last_status": "ok",
        "last_error": None,
        "outcome_counter": 4,
        "last_curation_status": "ok",
        "last_curated_count": 3,
        "last_curator_approved_count": 2,
        "last_curator_rejected_count": 1,
        "last_curator_gate_failures": {2: 1},
        "last_curation_error": None,
    }
