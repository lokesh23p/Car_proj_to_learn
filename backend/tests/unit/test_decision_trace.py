"""Unit tests for decision_trace.create_trace and update_outcome.

All AGE I/O is mocked — no live database required.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, call

import pytest

from backend.knowledge_graph.decision_trace import (
    canonicalize_outcome_status,
    create_trace,
    update_outcome,
)


def _make_client() -> AsyncMock:
    client = AsyncMock()
    client.execute_cypher = AsyncMock(return_value=[])
    return client


# ── create_trace ──────────────────────────────────────────────────────────────

class TestCreateTrace:
    @pytest.mark.asyncio
    async def test_returns_trace_id_with_prefix(self):
        client = _make_client()
        trace_id = await create_trace(
            client,
            session_id="sess-1",
            diagnosis={"summary": "Spark plug", "confidence": 0.8, "evidence": []},
            dtc_codes=["P0301"],
            vehicle_class="Toyota/Corolla",
        )
        assert trace_id.startswith("trace-")
        assert len(trace_id) == len("trace-") + 16
        # Verify vehicle_class was written to the CREATE params
        first_call_params = client.execute_cypher.call_args_list[0].kwargs["params"]
        assert first_call_params["vehicle_class"] == "Toyota/Corolla"

    @pytest.mark.asyncio
    async def test_creates_node_and_links_dtcs(self):
        client = _make_client()
        await create_trace(
            client,
            session_id="sess-1",
            diagnosis={"summary": "X", "confidence": 0.5, "evidence": []},
            dtc_codes=["P0301", "P0303"],
        )
        # 1 CREATE trace + 2 DTC MERGE calls (no part_uid) = 3 calls
        assert client.execute_cypher.await_count == 3

    @pytest.mark.asyncio
    async def test_links_component_when_part_uid_present(self):
        client = _make_client()
        await create_trace(
            client,
            session_id="sess-1",
            diagnosis={
                "summary": "Coil pack",
                "confidence": 0.7,
                "evidence": [],
                "root_cause_part_uid": "PWR.ENG.IGN.COIL.CYL1",
            },
            dtc_codes=["P0301"],
        )
        # 1 CREATE trace + 1 DTC MERGE + 1 Component MERGE = 3 calls
        assert client.execute_cypher.await_count == 3

    @pytest.mark.asyncio
    async def test_no_component_call_when_part_uid_absent(self):
        client = _make_client()
        await create_trace(
            client,
            session_id="sess-1",
            diagnosis={"summary": "Unknown", "confidence": 0.3, "evidence": []},
            dtc_codes=[],
        )
        # 1 CREATE trace only, no DTC or Component calls
        assert client.execute_cypher.await_count == 1

    @pytest.mark.asyncio
    async def test_skips_empty_dtc_codes(self):
        client = _make_client()
        await create_trace(
            client,
            session_id="sess-1",
            diagnosis={"summary": "X", "confidence": 0.5, "evidence": []},
            dtc_codes=["", None, "P0301"],  # type: ignore[list-item]
        )
        # 1 CREATE trace + 1 DTC MERGE (empty/None skipped) = 2 calls
        assert client.execute_cypher.await_count == 2

    @pytest.mark.asyncio
    async def test_rationale_joins_evidence(self):
        client = _make_client()
        await create_trace(
            client,
            session_id="sess-1",
            diagnosis={
                "summary": "X",
                "confidence": 0.6,
                "evidence": ["P0301 misfires", "KG weight 0.72"],
            },
            dtc_codes=[],
        )
        # The CREATE call (first) should pass rationale with newline-joined evidence
        first_call_params = client.execute_cypher.call_args_list[0].kwargs["params"]
        assert "P0301 misfires" in first_call_params["rationale"]
        assert "KG weight 0.72" in first_call_params["rationale"]


# ── update_outcome ────────────────────────────────────────────────────────────

class TestUpdateOutcome:
    @pytest.mark.parametrize(
        ("raw_status", "expected"),
        [
            ("confirmed", "confirmed"),
            ("denied", "denied"),
            ("partial", "partial"),
            ("success", "confirmed"),
            ("failed", "denied"),
            ("SUCCESS", "confirmed"),
            ("FAILED", "denied"),
            ("unknown", "partial"),
        ],
    )
    def test_canonicalize_outcome_status(self, raw_status: str, expected: str) -> None:
        assert canonicalize_outcome_status(raw_status) == expected

    @pytest.mark.asyncio
    async def test_returns_outcome_id_with_prefix(self):
        client = _make_client()
        outcome_id = await update_outcome(client, "trace-abc", "confirmed", 1.0)
        assert outcome_id.startswith("outcome-")

    @pytest.mark.asyncio
    async def test_executes_single_cypher_call(self):
        client = _make_client()
        await update_outcome(client, "trace-abc", "confirmed", 1.0)
        assert client.execute_cypher.await_count == 1

    @pytest.mark.asyncio
    async def test_passes_status_and_rating(self):
        client = _make_client()
        await update_outcome(client, "trace-abc", "denied", 0.2)
        params = client.execute_cypher.call_args.kwargs["params"]
        assert params["status"] == "denied"
        # score=0.2 → rating = round(0.2 * 5) = 1
        assert params["rating"] == 1

    @pytest.mark.asyncio
    async def test_repair_statuses_are_canonicalized_for_reflector_signal(self):
        client = _make_client()
        await update_outcome(client, "trace-abc", "success", 1.0)
        params = client.execute_cypher.call_args.kwargs["params"]
        assert params["status"] == "confirmed"

    @pytest.mark.asyncio
    async def test_rating_clamped_to_1_5(self):
        client = _make_client()
        await update_outcome(client, "trace-abc", "confirmed", 2.0)  # score > 1
        params = client.execute_cypher.call_args.kwargs["params"]
        assert params["rating"] == 5

    @pytest.mark.asyncio
    async def test_failure_reason_included(self):
        client = _make_client()
        await update_outcome(
            client, "trace-abc", "denied", 0.2, failure_reason="Wrong part"
        )
        params = client.execute_cypher.call_args.kwargs["params"]
        assert params["correction"] == "Wrong part"

    @pytest.mark.asyncio
    async def test_failure_reason_defaults_to_empty_string(self):
        client = _make_client()
        await update_outcome(client, "trace-abc", "partial", 0.6)
        params = client.execute_cypher.call_args.kwargs["params"]
        assert params["correction"] == ""

    @pytest.mark.asyncio
    async def test_unique_outcome_ids(self):
        client = _make_client()
        id1 = await update_outcome(client, "trace-abc", "confirmed", 1.0)
        id2 = await update_outcome(client, "trace-abc", "confirmed", 1.0)
        assert id1 != id2
