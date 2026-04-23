"""Unit tests for BayesianKGUpdater and the pure bayesian_update function.

All AGE I/O is mocked — no live database required.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.knowledge_graph.bayesian_updater import (
    BayesianKGUpdater,
    bayesian_update,
)


# ── pure function tests ───────────────────────────────────────────────────────

class TestBayesianUpdatePure:
    def test_alpha_at_n2(self):
        # alpha = 2 / (2 + 1) = 0.667
        p_new, n_new = bayesian_update(0.5, 2, 1.0)
        assert n_new == 3
        assert abs(p_new - (2 / 3 * 1.0 + 1 / 3 * 0.5)) < 1e-9

    def test_alpha_decays_at_n50(self):
        # alpha = 2 / 51 ≈ 0.039
        alpha = 2.0 / 51
        p_new, _ = bayesian_update(0.5, 50, 1.0)
        assert abs(p_new - (alpha * 1.0 + (1 - alpha) * 0.5)) < 1e-9

    def test_convergence_10_confirmations(self):
        # Start at n=2 (matches spec example: α=0.67 on first feedback).
        # After 10 confirmations the weight should approach 1.0.
        p, n = 0.5, 2
        for _ in range(10):
            p, n = bayesian_update(p, n, 1.0)
        assert p > 0.95

    def test_denial_decreases_weight(self):
        p_new, _ = bayesian_update(0.7, 4, 0.0)
        assert p_new < 0.7

    def test_boundary_p1_obs1(self):
        p_new, _ = bayesian_update(1.0, 10, 1.0)
        assert abs(p_new - 1.0) < 1e-9

    def test_boundary_p0_obs0(self):
        p_new, _ = bayesian_update(0.0, 10, 0.0)
        assert abs(p_new - 0.0) < 1e-9

    def test_invalid_p_old_raises(self):
        with pytest.raises(ValueError, match="p_old out of range"):
            bayesian_update(1.1, 0, 1.0)

    def test_negative_p_old_raises(self):
        with pytest.raises(ValueError):
            bayesian_update(-0.1, 0, 1.0)

    def test_invalid_observation_raises(self):
        with pytest.raises(ValueError, match="observation must be 0.0 or 1.0"):
            bayesian_update(0.5, 0, 0.5)

    def test_evidence_n_increments(self):
        _, n_new = bayesian_update(0.5, 7, 1.0)
        assert n_new == 8


# ── BayesianKGUpdater with mocked AGE client ──────────────────────────────────

def _make_updater(fetch_return=None):
    """Return a BayesianKGUpdater with a fully mocked AsyncAGEClient."""
    mock_client = AsyncMock()
    updater = BayesianKGUpdater(mock_client)
    # Patch _fetch_edge to return a controlled value
    updater._fetch_edge = AsyncMock(return_value=fetch_return)
    updater._set_edge = AsyncMock()
    return updater, mock_client


class TestUpdateOnConfirmation:
    @pytest.mark.asyncio
    async def test_calls_fetch_and_set(self):
        updater, _ = _make_updater(fetch_return=(0.5, 2))
        p_new = await updater.update_on_confirmation("P0301", "PART.A", "trace-1")
        updater._fetch_edge.assert_awaited_once_with("P0301", "PART.A")
        # alpha = 2/3, p_new = 2/3 * 1.0 + 1/3 * 0.5 = 0.833...
        assert abs(p_new - (2 / 3 + 1 / 3 * 0.5)) < 1e-6
        updater._set_edge.assert_awaited_once_with("P0301", "PART.A", pytest.approx(p_new, abs=1e-6), 3)

    @pytest.mark.asyncio
    async def test_missing_edge_returns_default(self):
        updater, _ = _make_updater(fetch_return=None)
        p_new = await updater.update_on_confirmation("P0301", "PART.A", "trace-1")
        assert p_new == 0.5
        updater._set_edge.assert_not_awaited()


class TestUpdateOnDenial:
    @pytest.mark.asyncio
    async def test_weight_decreases(self):
        updater, _ = _make_updater(fetch_return=(0.5, 2))
        p_new = await updater.update_on_denial("P0301", "PART.A", "trace-1")
        # alpha = 2/3, p_new = 2/3 * 0.0 + 1/3 * 0.5 = 0.1667
        assert abs(p_new - (1 / 3 * 0.5)) < 1e-6
        assert p_new < 0.5

    @pytest.mark.asyncio
    async def test_missing_edge_returns_default(self):
        updater, _ = _make_updater(fetch_return=None)
        p_new = await updater.update_on_denial("P0301", "PART.A", "trace-1")
        assert p_new == 0.5


class TestUpdateOnCorrection:
    @pytest.mark.asyncio
    async def test_wrong_decreases_correct_increases(self, tmp_path):
        updater, _ = _make_updater()
        # Both parts exist with weight 0.5, evidence_n=2
        updater._fetch_edge = AsyncMock(return_value=(0.5, 2))
        updater._set_edge = AsyncMock()

        with patch("backend.knowledge_graph.bayesian_updater._DPO_DIR", tmp_path):
            wrong_w, correct_w = await updater.update_on_correction(
                "P0301", "PART.WRONG", "PART.CORRECT", "trace-1"
            )

        assert wrong_w < 0.5   # denial pushed it down
        assert correct_w > 0.5  # confirmation pushed it up

    @pytest.mark.asyncio
    async def test_creates_edge_when_correct_part_missing(self, tmp_path):
        updater, mock_client = _make_updater()
        # Wrong part exists; correct part does NOT exist
        call_count = 0

        async def fetch_side_effect(dtc, part):
            nonlocal call_count
            call_count += 1
            if part == "PART.WRONG":
                return (0.5, 2)
            return None  # correct part has no edge

        updater._fetch_edge = AsyncMock(side_effect=fetch_side_effect)
        updater._set_edge = AsyncMock()

        with patch("backend.knowledge_graph.bayesian_updater._DPO_DIR", tmp_path):
            wrong_w, correct_w = await updater.update_on_correction(
                "P0301", "PART.WRONG", "PART.NEW", "trace-1"
            )

        assert wrong_w < 0.5
        # New edge gets strong prior
        assert correct_w == pytest.approx(0.67)
        # execute_cypher should have been called to CREATE the edge
        assert mock_client.execute_cypher.await_count >= 1

    @pytest.mark.asyncio
    async def test_dpo_pair_written_to_disk(self, tmp_path):
        updater, _ = _make_updater(fetch_return=(0.5, 2))
        updater._set_edge = AsyncMock()

        with patch("backend.knowledge_graph.bayesian_updater._DPO_DIR", tmp_path):
            await updater.update_on_correction(
                "P0301", "PART.WRONG", "PART.CORRECT", "trace-abc"
            )

        jsonl_files = list(tmp_path.glob("dpo_pairs_*.jsonl"))
        assert len(jsonl_files) == 1, "Expected exactly one JSONL file"

        lines = jsonl_files[0].read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1

        pair = json.loads(lines[0])
        assert pair["trace_id"] == "trace-abc"
        assert pair["dtc_code"] == "P0301"
        assert pair["preferred"]["part_uid"] == "PART.CORRECT"
        assert pair["rejected"]["part_uid"] == "PART.WRONG"
        assert "prompt" in pair
        assert "timestamp" in pair

    @pytest.mark.asyncio
    async def test_dpo_pair_appends_on_second_call(self, tmp_path):
        updater, _ = _make_updater(fetch_return=(0.5, 2))
        updater._set_edge = AsyncMock()

        with patch("backend.knowledge_graph.bayesian_updater._DPO_DIR", tmp_path):
            await updater.update_on_correction("P0301", "A", "B", "trace-1")
            await updater.update_on_correction("P0303", "C", "D", "trace-2")

        jsonl_files = list(tmp_path.glob("dpo_pairs_*.jsonl"))
        lines = jsonl_files[0].read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 2
