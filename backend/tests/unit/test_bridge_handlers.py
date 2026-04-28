"""Unit tests for bridge handler logic."""
from __future__ import annotations

from typing import Any

import pytest

from backend.core.state import DiagnosticState


class TestDiagnosticStateFields:
    def test_active_repair_diagnosis_id_field_exists(self) -> None:
        state: DiagnosticState = {}
        state["active_repair_diagnosis_id"] = "diag-001"
        assert state["active_repair_diagnosis_id"] == "diag-001"

    def test_active_repair_diagnosis_id_accepts_none(self) -> None:
        state: DiagnosticState = {}
        state["active_repair_diagnosis_id"] = None
        assert state.get("active_repair_diagnosis_id") is None


# ── shared test helpers ───────────────────────────────────────────────────────

class MockBus:
    """Captures publish calls for assertion."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def publish(self, subject: str, payload: dict[str, Any]) -> None:
        self.events.append((subject, payload))

    def commands(self) -> list[dict[str, Any]]:
        return [p for s, p in self.events if s == "bridge.command"]

    def workflow_starts(self) -> list[dict[str, Any]]:
        return [p for s, p in self.events if s == "workflow.start"]


def _seed_session(
    session_id: str,
    diagnosis_id: str,
    extra_state: dict[str, Any] | None = None,
) -> None:
    """Seed a bridge session with a single diagnosis."""
    from backend.core import bridge as bridge_mod

    session = bridge_mod.get_session(session_id)
    state = bridge_mod._diagnostic_state(session_id)
    state["diagnoses"] = [
        {
            "id": diagnosis_id,
            "summary": "Test diagnosis",
            "root_cause_part_uid": "PWR.ENG.OIL.SENSOR",
            "confidence": 0.9,
            "evidence": [],
            "alternatives": [],
            "recommended_action": "Inspect sensor",
        }
    ]
    if extra_state:
        state.update(extra_state)
    session["diagnostic_state"] = state


# ── Task 2: workflow cache logic ──────────────────────────────────────────────

class TestWorkflowCacheLogic:
    def setup_method(self) -> None:
        from backend.core import bridge as bridge_mod
        bridge_mod.SESSION_STORE.clear()

    @pytest.mark.asyncio
    async def test_same_diagnosis_reuses_existing_steps(self) -> None:
        """If steps exist for THIS diagnosis_id, return cached without running engine."""
        from backend.core import bridge as bridge_mod

        sid, did = "s1", "diag-same"
        _seed_session(sid, did, {
            "repair_steps": [{"index": 1, "instruction": "Do A", "outcome": None}],
            "active_repair_diagnosis_id": did,
        })
        bus = MockBus()
        result = await bridge_mod.handle_start_repair_workflow(
            {"session_id": sid, "diagnosis_id": did}, bus
        )
        assert result["reused_existing"] is True
        assert result["step_count"] == 1

    @pytest.mark.asyncio
    async def test_different_diagnosis_clears_stale_steps(self) -> None:
        """If steps exist for a DIFFERENT diagnosis_id, they must be cleared before re-generating."""
        from backend.core import bridge as bridge_mod

        sid, did_old, did_new = "s2", "diag-old", "diag-new"
        session = bridge_mod.get_session(sid)
        state = bridge_mod._diagnostic_state(sid)
        state["diagnoses"] = [
            {
                "id": did_old, "summary": "Old", "root_cause_part_uid": "X",
                "confidence": 0.9, "evidence": [], "alternatives": [],
                "recommended_action": "",
            },
            {
                "id": did_new, "summary": "New", "root_cause_part_uid": "Y",
                "confidence": 0.8, "evidence": [], "alternatives": [],
                "recommended_action": "",
            },
        ]
        state["repair_steps"] = [{"index": 1, "instruction": "Old step", "outcome": None}]
        state["active_repair_diagnosis_id"] = did_old
        session["diagnostic_state"] = state

        bus = MockBus()
        # Engine is None in unit tests — returns "engine_unavailable" but MUST NOT reuse
        result = await bridge_mod.handle_start_repair_workflow(
            {"session_id": sid, "diagnosis_id": did_new}, bus
        )
        assert result.get("reused_existing") is not True, (
            "Must not reuse old diagnosis steps for a new diagnosis"
        )
        # State must be cleared and persisted
        fresh_state = bridge_mod._diagnostic_state(sid)
        assert fresh_state.get("repair_steps") in ([], None)
        assert fresh_state.get("active_repair_diagnosis_id") is None

    @pytest.mark.asyncio
    async def test_start_workflow_notification_includes_diagnosis_id(self) -> None:
        """start_workflow bus event must carry diagnosis_id so the client can set workflowDiagnosisId."""
        from backend.core import bridge as bridge_mod

        sid, did = "s3", "diag-notify"
        _seed_session(sid, did, {
            "repair_steps": [{"index": 1, "instruction": "Step 1", "outcome": None}],
            "active_repair_diagnosis_id": did,
        })
        bus = MockBus()
        await bridge_mod.handle_start_repair_workflow(
            {"session_id": sid, "diagnosis_id": did}, bus
        )
        starts = bus.workflow_starts()
        assert len(starts) == 1
        assert starts[0].get("diagnosis_id") == did


# ── Task 3: repair_completed ──────────────────────────────────────────────────

class TestRepairCompleted:
    def setup_method(self) -> None:
        from backend.core import bridge as bridge_mod
        bridge_mod.SESSION_STORE.clear()

    @pytest.mark.asyncio
    async def test_repair_completed_clears_repair_state(self) -> None:
        """After repair_completed, repair_steps and active_repair_diagnosis_id are cleared."""
        from backend.core import bridge as bridge_mod

        sid, did = "s4", "diag-clear"
        session = bridge_mod.get_session(sid)
        state = bridge_mod._diagnostic_state(sid)
        state["repair_steps"] = [{"index": 1, "instruction": "Step 1", "outcome": "pass"}]
        state["active_repair_diagnosis_id"] = did
        session["diagnostic_state"] = state

        bus = MockBus()
        await bridge_mod.handle_repair_completed(
            {"session_id": sid, "diagnosis_id": did, "outcome": "success"}, bus
        )

        fresh = bridge_mod._diagnostic_state(sid)
        assert fresh.get("repair_steps") in ([], None)
        assert fresh.get("active_repair_diagnosis_id") is None

    @pytest.mark.asyncio
    async def test_repair_completed_does_not_clear_different_diagnosis(self) -> None:
        """repair_completed for diagnosis A must not clear state if diagnosis B is active."""
        from backend.core import bridge as bridge_mod

        sid, did_a, did_b = "s5", "diag-a", "diag-b"
        session = bridge_mod.get_session(sid)
        state = bridge_mod._diagnostic_state(sid)
        state["repair_steps"] = [{"index": 1, "instruction": "Step B", "outcome": None}]
        state["active_repair_diagnosis_id"] = did_b
        session["diagnostic_state"] = state

        bus = MockBus()
        await bridge_mod.handle_repair_completed(
            {"session_id": sid, "diagnosis_id": did_a, "outcome": "success"}, bus
        )

        fresh = bridge_mod._diagnostic_state(sid)
        assert len(fresh.get("repair_steps") or []) == 1

    @pytest.mark.asyncio
    async def test_repair_completed_publishes_resolved_status(self) -> None:
        """outcome=success → diagnosis_status_updated with status=resolved."""
        from backend.core import bridge as bridge_mod

        sid, did = "s6", "diag-resolved"
        bridge_mod.get_session(sid)

        bus = MockBus()
        await bridge_mod.handle_repair_completed(
            {"session_id": sid, "diagnosis_id": did, "outcome": "success"}, bus
        )

        cmds = bus.commands()
        status_updates = [c for c in cmds if c.get("method") == "diagnosis_status_updated"]
        assert len(status_updates) == 1
        assert status_updates[0]["params"]["diagnosis_id"] == did
        assert status_updates[0]["params"]["status"] == "resolved"

    @pytest.mark.asyncio
    async def test_repair_completed_publishes_rejected_on_failed(self) -> None:
        """outcome=failed → diagnosis_status_updated with status=rejected."""
        from backend.core import bridge as bridge_mod

        sid, did = "s7", "diag-failed"
        bridge_mod.get_session(sid)

        bus = MockBus()
        await bridge_mod.handle_repair_completed(
            {"session_id": sid, "diagnosis_id": did, "outcome": "failed"}, bus
        )

        cmds = bus.commands()
        status_updates = [c for c in cmds if c.get("method") == "diagnosis_status_updated"]
        assert status_updates[0]["params"]["status"] == "rejected"

    @pytest.mark.asyncio
    async def test_repair_completed_partial_maps_to_resolved(self) -> None:
        """outcome=partial → status=resolved (partial success still closes the card)."""
        from backend.core import bridge as bridge_mod

        sid, did = "s8", "diag-partial"
        bridge_mod.get_session(sid)

        bus = MockBus()
        await bridge_mod.handle_repair_completed(
            {"session_id": sid, "diagnosis_id": did, "outcome": "partial"}, bus
        )

        cmds = bus.commands()
        status_updates = [c for c in cmds if c.get("method") == "diagnosis_status_updated"]
        assert status_updates[0]["params"]["status"] == "resolved"
