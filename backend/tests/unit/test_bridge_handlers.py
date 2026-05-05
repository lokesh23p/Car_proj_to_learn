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

    def diagnosis_status_updates(self) -> list[dict[str, Any]]:
        return [
            p
            for s, p in self.events
            if s == "bridge.command" and p.get("method") == "diagnosis_status_updated"
        ]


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

        status_updates = bus.diagnosis_status_updates()
        assert len(status_updates) == 1
        assert status_updates[0]["params"]["diagnosis_id"] == did
        assert status_updates[0]["params"]["status"] == "in_repair"

    @pytest.mark.asyncio
    async def test_auto_workflow_notification_infers_primary_diagnosis_id(self) -> None:
        """Auto-generated repair steps should still mark the primary diagnosis in repair."""
        from backend.core import bridge as bridge_mod

        sid, did = "s4", "diag-auto-notify"
        _seed_session(sid, did, {
            "repair_steps": [{"index": 1, "instruction": "Step 1", "outcome": None}],
            "active_repair_diagnosis_id": None,
        })
        session = bridge_mod.get_session(sid)
        state = bridge_mod._diagnostic_state(sid)
        bus = MockBus()

        await bridge_mod._maybe_publish_workflow_start(
            session=session,
            session_id=sid,
            state=state,
            bus=bus,
        )

        starts = bus.workflow_starts()
        assert len(starts) == 1
        assert starts[0].get("diagnosis_id") == did
        assert state.get("active_repair_diagnosis_id") == did

        status_updates = bus.diagnosis_status_updates()
        assert len(status_updates) == 1
        assert status_updates[0]["params"]["diagnosis_id"] == did
        assert status_updates[0]["params"]["status"] == "in_repair"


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
    async def test_repair_completed_records_scheduler_outcome_after_trace_update(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Successful KG outcome writes increment the ACE reflection counter."""
        from unittest.mock import AsyncMock, MagicMock
        from backend.core import bridge as bridge_mod

        sid, did = "s-ace-repair", "diag-ace-repair"
        state = bridge_mod._diagnostic_state(sid)
        state["diagnosis_traces"] = {did: {"trace_id": "trace-ace-repair"}}
        bridge_mod.get_session(sid)["diagnostic_state"] = state

        original_age = bridge_mod._age_client
        bridge_mod._age_client = MagicMock()
        recorder = MagicMock()
        monkeypatch.setattr(
            "backend.knowledge_graph.decision_trace.update_outcome",
            AsyncMock(),
        )
        monkeypatch.setattr(bridge_mod, "get_ace_scheduler", MagicMock(return_value=recorder))

        try:
            await bridge_mod.handle_repair_completed(
                {"session_id": sid, "diagnosis_id": did, "outcome": "success"},
                MockBus(),
            )
        finally:
            bridge_mod._age_client = original_age

        recorder.record_outcome.assert_called_once_with()

    @pytest.mark.asyncio
    async def test_repair_completed_maps_failed_to_denied_for_outcome_status(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """repair_completed outcome=failed writes canonical denied status."""
        from unittest.mock import AsyncMock, MagicMock
        from backend.core import bridge as bridge_mod

        sid, did = "s-ace-failed-map", "diag-ace-failed-map"
        state = bridge_mod._diagnostic_state(sid)
        state["diagnosis_traces"] = {did: {"trace_id": "trace-ace-failed-map"}}
        bridge_mod.get_session(sid)["diagnostic_state"] = state

        original_age = bridge_mod._age_client
        bridge_mod._age_client = MagicMock()
        update_outcome_mock = AsyncMock()
        monkeypatch.setattr(
            "backend.knowledge_graph.decision_trace.update_outcome",
            update_outcome_mock,
        )
        monkeypatch.setattr(bridge_mod, "get_ace_scheduler", MagicMock(return_value=MagicMock()))

        try:
            await bridge_mod.handle_repair_completed(
                {"session_id": sid, "diagnosis_id": did, "outcome": "failed"},
                MockBus(),
            )
        finally:
            bridge_mod._age_client = original_age

        assert update_outcome_mock.await_count == 1
        status_arg = update_outcome_mock.await_args.args[2]
        assert status_arg == "denied"


# ── Fixture: bridge module with mocked AGE client ────────────────────────────

@pytest.fixture
def bridge_with_mock_age():
    from unittest.mock import AsyncMock, MagicMock
    from backend.core import bridge as bridge_mod

    mock_age = MagicMock()
    mock_age.execute_cypher = AsyncMock()

    original = bridge_mod._age_client
    bridge_mod._age_client = mock_age
    yield bridge_mod, mock_age
    bridge_mod._age_client = original


# ── Task 4: handle_list_pending_reviews ───────────────────────────────────────

@pytest.mark.asyncio
async def test_list_pending_reviews_returns_curator_approved(bridge_with_mock_age):
    """list_pending_reviews returns only curator_approved proposals."""
    bridge, mock_age = bridge_with_mock_age
    mock_age.execute_cypher.return_value = [
        {
            "id": "prop-abc",
            "dtc_pattern": "P0301",
            "vehicle_class": "Toyota/Corolla",
            "evidence_count": 5,
            "confirmation_rate": 0.8,
            "denial_rate": 0.2,
            "proposed_change": "Increase CAUSED_BY weight",
            "supporting_trace_ids": '["t1","t2","t3"]',
            "curator_reason": "All 5 gates passed",
            "created_at": 1700000000.0,
        }
    ]
    result = await bridge.handle_list_pending_reviews({}, None)
    assert result["result"]["count"] == 1
    assert result["result"]["proposals"][0]["id"] == "prop-abc"
    assert result["result"]["proposals"][0]["dtc_pattern"] == "P0301"


@pytest.mark.asyncio
async def test_list_pending_reviews_empty_when_none(bridge_with_mock_age):
    bridge, mock_age = bridge_with_mock_age
    mock_age.execute_cypher.return_value = []
    result = await bridge.handle_list_pending_reviews({}, None)
    assert result["result"]["count"] == 0
    assert result["result"]["proposals"] == []


class TestStepOutcomeReplan:
    def setup_method(self) -> None:
        from backend.core import bridge as bridge_mod
        bridge_mod.SESSION_STORE.clear()
        bridge_mod.set_repair_replan_agent(None)

    @pytest.mark.asyncio
    async def test_failed_step_replans_and_publishes_workflow(self) -> None:
        from backend.core import bridge as bridge_mod

        sid, did = "s-replan", "diag-replan"
        _seed_session(
            sid,
            did,
            {
                "repair_steps": [
                    {
                        "index": 1,
                        "instruction": "Remove cover",
                        "part_uids": ["PWR.ENG.COVER.MAIN.TOP"],
                        "tools": [],
                        "torque_nm": None,
                        "warning": None,
                        "estimated_minutes": 2,
                        "3d_action": "highlight",
                        "outcome": "pass",
                        "motion": [],
                    },
                    {
                        "index": 2,
                        "instruction": "Remove plug",
                        "part_uids": ["PWR.ENG.IGN.SPARKPLUG.CYL1"],
                        "tools": [],
                        "torque_nm": 25,
                        "warning": None,
                        "estimated_minutes": 5,
                        "3d_action": "focus",
                        "outcome": None,
                        "motion": [],
                    },
                ],
                "active_repair_diagnosis_id": did,
            },
        )
        bus = MockBus()

        result = await bridge_mod.handle_step_outcome(
            {
                "session_id": sid,
                "step_index": 2,
                "outcome": "fail",
                "details": "bolt stripped in head",
            },
            bus,
        )

        assert result["replanned"] is True
        assert result["replan_status"] == "updated_workflow"
        assert result["issue_type"] == "fastener_problem"
        assert result["step_count"] >= 3

        starts = bus.workflow_starts()
        assert len(starts) == 1
        assert starts[0]["diagnosis_id"] == did
        assert starts[0]["active_step"] == 3
        assert starts[0]["steps"][1]["outcome"] == "fail"
        assert starts[0]["steps"][1]["blocked"] is True
        assert starts[0]["steps"][2]["replanned_from_step"] == 2

        ai_events = [p for s, p in bus.events if s == "chat.ai_response"]
        assert ai_events
        assert "Replanned" in ai_events[0]["text"]

        commands = bus.commands()
        assert any(c.get("method") == "highlight_parts" for c in commands)

    @pytest.mark.asyncio
    async def test_failed_step_uses_configured_replan_agent(self) -> None:
        from backend.core import bridge as bridge_mod

        class FakeReplanAgent:
            async def replan_after_step_failure(
                self,
                state: dict[str, Any],
                *,
                step_index: int,
                details: str | None,
            ) -> dict[str, Any]:
                state["repair_steps"] = [
                    {
                        "index": 1,
                        "instruction": "Original completed step",
                        "part_uids": ["PWR.ENG.BLOCK"],
                        "tools": [],
                        "torque_nm": None,
                        "warning": None,
                        "estimated_minutes": 1,
                        "3d_action": "highlight",
                        "outcome": "pass",
                        "motion": [],
                    },
                    {
                        "index": 2,
                        "instruction": "Configured agent recovery step",
                        "part_uids": ["PWR.ENG.BLOCK"],
                        "tools": ["thermal camera"],
                        "torque_nm": None,
                        "warning": "Let the engine cool before touching the harness.",
                        "estimated_minutes": 10,
                        "3d_action": "focus",
                        "outcome": None,
                        "replanned_from_step": step_index,
                        "replan_reason": "safety_issue",
                        "motion": [],
                    },
                ]
                return {
                    "status": "updated_workflow",
                    "issue_type": "safety_issue",
                    "message": f"configured replan used: {details}",
                    "step_count": 2,
                }

        sid, did = "s-configured-replan", "diag-configured-replan"
        _seed_session(
            sid,
            did,
            {
                "repair_steps": [
                    {
                        "index": 1,
                        "instruction": "Inspect hot harness",
                        "part_uids": ["PWR.ENG.BLOCK"],
                        "tools": [],
                        "torque_nm": None,
                        "warning": None,
                        "estimated_minutes": 5,
                        "3d_action": "focus",
                        "outcome": None,
                        "motion": [],
                    }
                ],
                "active_repair_diagnosis_id": did,
            },
        )
        bridge_mod.set_repair_replan_agent(FakeReplanAgent())
        bus = MockBus()

        result = await bridge_mod.handle_step_outcome(
            {
                "session_id": sid,
                "step_index": 1,
                "outcome": "fail",
                "details": "area is too hot to touch",
            },
            bus,
        )

        assert result["replanned"] is True
        assert result["issue_type"] == "safety_issue"
        starts = bus.workflow_starts()
        assert starts[0]["steps"][1]["instruction"] == "Configured agent recovery step"
        ai_events = [p for s, p in bus.events if s == "chat.ai_response"]
        assert ai_events[0]["text"].startswith("configured replan used")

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


# ── Task 5: handle_submit_skill_review ────────────────────────────────────────

@pytest.mark.asyncio
async def test_submit_skill_review_approve(bridge_with_mock_age):
    bridge, mock_age = bridge_with_mock_age
    # RETURN p.id row signals that the MATCH found a curator_approved proposal
    mock_age.execute_cypher.return_value = [{"id": "prop-abc"}]
    result = await bridge.handle_submit_skill_review(
        {
            "proposal_id": "prop-abc",
            "decision": "approve",
            "technician_id": "tech-01",
            "notes": "Looks good",
        },
        None,
    )
    assert result["result"]["status"] == "approved"
    assert result["result"]["proposal_id"] == "prop-abc"
    mock_age.execute_cypher.assert_called_once()
    call_params = mock_age.execute_cypher.call_args[1]["params"]
    assert call_params["status"] == "human_approved"


@pytest.mark.asyncio
async def test_submit_skill_review_deny(bridge_with_mock_age):
    bridge, mock_age = bridge_with_mock_age
    mock_age.execute_cypher.return_value = [{"id": "prop-xyz"}]
    result = await bridge.handle_submit_skill_review(
        {"proposal_id": "prop-xyz", "decision": "deny", "technician_id": "tech-01"},
        None,
    )
    assert result["result"]["status"] == "denied"
    call_params = mock_age.execute_cypher.call_args[1]["params"]
    assert call_params["status"] == "human_denied"


@pytest.mark.asyncio
async def test_submit_skill_review_invalid_decision(bridge_with_mock_age):
    bridge, mock_age = bridge_with_mock_age
    result = await bridge.handle_submit_skill_review(
        {"proposal_id": "prop-abc", "decision": "maybe"},
        None,
    )
    assert "error" in result
    mock_age.execute_cypher.assert_not_called()


@pytest.mark.asyncio
async def test_submit_skill_review_missing_proposal_id(bridge_with_mock_age):
    bridge, mock_age = bridge_with_mock_age
    result = await bridge.handle_submit_skill_review({"decision": "approve"}, None)
    assert "error" in result


@pytest.mark.asyncio
async def test_submit_skill_review_not_curator_approved_returns_error(bridge_with_mock_age):
    """submit_skill_review returns error when proposal is not in curator_approved status.

    The Cypher MATCH now filters by status='curator_approved', so proposals
    in any other state (e.g., pending, human_approved, promoted) return no
    rows and trigger the guard.
    """
    bridge, mock_age = bridge_with_mock_age
    # Empty return → MATCH found no curator_approved proposal with this ID
    mock_age.execute_cypher.return_value = []
    result = await bridge.handle_submit_skill_review(
        {"proposal_id": "prop-not-ready", "decision": "approve"},
        None,
    )
    assert "error" in result
    assert "not found" in result["error"]["message"] or "curator_approved" in result["error"]["message"]


# ── Task 6: handle_promote_skill_version ─────────────────────────────────────

@pytest.mark.asyncio
async def test_handle_promote_skill_version_success(bridge_with_mock_age):
    bridge, _ = bridge_with_mock_age
    from unittest.mock import patch, AsyncMock as AM
    with patch(
        "backend.knowledge_graph.skill_version_manager.promote_proposal",
        new=AM(return_value={
            "new_version": "0.2.0",
            "skill_name": "dtc-pattern-analysis",
            "success_rate": 0.8,
            "new_version_id": "sv-new",
        }),
    ):
        result = await bridge.handle_promote_skill_version(
            {"proposal_id": "prop-abc"}, None
        )
    assert result["result"]["new_version"] == "0.2.0"
    assert result["result"]["skill_name"] == "dtc-pattern-analysis"


@pytest.mark.asyncio
async def test_handle_promote_skill_version_missing_id(bridge_with_mock_age):
    bridge, _ = bridge_with_mock_age
    result = await bridge.handle_promote_skill_version({}, None)
    assert "error" in result


@pytest.mark.asyncio
async def test_promote_skill_version_rejected_when_not_human_approved(bridge_with_mock_age):
    """promote_skill_version returns an error when the proposal lacks human_approved status.

    The promote_proposal function queries with status='human_approved'; an
    empty result means the proposal either doesn't exist or wasn't approved,
    and the bridge must surface that as an error.
    """
    bridge, mock_age = bridge_with_mock_age
    # promote_proposal's first execute_cypher call (fetch human_approved) returns empty
    mock_age.execute_cypher.return_value = []
    result = await bridge.handle_promote_skill_version(
        {"proposal_id": "prop-curator-only"}, None
    )
    assert "error" in result
    assert result["error"]["code"] == -32603  # INTERNAL_ERROR
    assert "not human_approved" in result["error"]["message"] or "not found" in result["error"]["message"]


# ── Task 4 acceptance: full operator flow ─────────────────────────────────────

class TestFullReviewToPromotionFlow:
    """End-to-end operator flow: list_pending_reviews → submit_skill_review → promote_skill_version.

    Acceptance criterion (checklist item 4):
        A curated proposal can be reviewed and promoted in a single supported
        runtime path.
    """

    def setup_method(self) -> None:
        from backend.core import bridge as bridge_mod
        bridge_mod.SESSION_STORE.clear()

    @pytest.mark.asyncio
    async def test_full_review_to_promotion_three_step_flow(self, bridge_with_mock_age):
        bridge, mock_age = bridge_with_mock_age
        proposal_id = "prop-e2e-flow"

        # Wire up execute_cypher responses for the entire flow in call order:
        #   step 1 — list_pending_reviews (1 call)
        #   step 2 — submit_skill_review  (1 call: SET + RETURN)
        #   step 3 — promote_skill_version → promote_proposal (6 calls)
        mock_age.execute_cypher.side_effect = [
            # list_pending_reviews: return one curator_approved proposal
            [
                {
                    "id": proposal_id,
                    "dtc_pattern": "P0301",
                    "vehicle_class": "Toyota/Corolla",
                    "evidence_count": 5,
                    "confirmation_rate": 0.8,
                    "denial_rate": 0.1,
                    "proposed_change": "Increase CAUSED_BY weight for P0301 → spark plug",
                    "supporting_trace_ids": '["t1","t2","t3"]',
                    "curator_reason": "All 5 gates passed",
                    "created_at": 1700000000.0,
                }
            ],
            # submit_skill_review: MATCH curator_approved + SET + RETURN p.id
            [{"id": proposal_id}],
            # promote_proposal [1/6]: fetch human_approved proposal
            [
                {
                    "id": proposal_id,
                    "dtc_pattern": "P0301",
                    "vehicle_class": "Toyota/Corolla",
                    "proposed_change": "Increase CAUSED_BY weight",
                    "supporting_trace_ids": '["t1","t2","t3"]',
                }
            ],
            # promote_proposal [2/6]: find current SkillVersion
            [{"skill_name": "dtc-pattern-analysis", "version": "0.1.0", "version_id": "sv-001"}],
            # promote_proposal [3/6]: calculate_success_rate
            [{"total": 5, "confirmed": 4}],
            # promote_proposal [4/6]: CREATE new SkillVersion node
            [],
            # promote_proposal [5/6]: CREATE SUPERSEDES edge
            [],
            # promote_proposal [6/6]: mark proposal promoted
            [],
        ]

        # ── Step 1: List curator-approved proposals ───────────────────────────
        list_result = await bridge.handle_list_pending_reviews({}, None)
        assert list_result["result"]["count"] == 1
        proposal = list_result["result"]["proposals"][0]
        assert proposal["id"] == proposal_id
        assert proposal["dtc_pattern"] == "P0301"
        assert proposal["supporting_trace_ids"] == ["t1", "t2", "t3"]  # deserialized

        # ── Step 2: Technician approves the proposal ──────────────────────────
        submit_result = await bridge.handle_submit_skill_review(
            {
                "proposal_id": proposal_id,
                "decision": "approve",
                "technician_id": "tech-senior-01",
                "notes": "Consistent with field experience on 2020 Corolla",
            },
            None,
        )
        assert "error" not in submit_result
        assert submit_result["result"]["status"] == "approved"
        assert submit_result["result"]["proposal_id"] == proposal_id
        # Verify the Cypher SET used human_approved (not curator_approved)
        submit_call_params = mock_age.execute_cypher.call_args_list[1][1]["params"]
        assert submit_call_params["status"] == "human_approved"
        assert submit_call_params["technician_id"] == "tech-senior-01"

        # ── Step 3: Promote to new SkillVersion ───────────────────────────────
        promote_result = await bridge.handle_promote_skill_version(
            {"proposal_id": proposal_id}, None
        )
        assert "error" not in promote_result
        assert promote_result["result"]["new_version"] == "0.2.0"
        assert promote_result["result"]["skill_name"] == "dtc-pattern-analysis"
        assert promote_result["result"]["success_rate"] == pytest.approx(0.8)
        assert "new_version_id" in promote_result["result"]

        # Total execute_cypher calls: 1 (list) + 1 (submit) + 6 (promote) = 8
        assert mock_age.execute_cypher.call_count == 8

    @pytest.mark.asyncio
    async def test_deny_path_does_not_allow_subsequent_promotion(self, bridge_with_mock_age):
        """When a technician denies a proposal, promotion must fail.

        After submit_skill_review sets status='human_denied', the promote
        step's MATCH (status='human_approved') returns nothing, so promote
        returns an error rather than creating a SkillVersion.
        """
        bridge, mock_age = bridge_with_mock_age
        proposal_id = "prop-denied-flow"

        mock_age.execute_cypher.side_effect = [
            # submit_skill_review: deny — MATCH curator_approved + RETURN p.id
            [{"id": proposal_id}],
            # promote_proposal: fetch with status='human_approved' → not found
            [],
        ]

        deny_result = await bridge.handle_submit_skill_review(
            {"proposal_id": proposal_id, "decision": "deny", "technician_id": "tech-02"},
            None,
        )
        assert deny_result["result"]["status"] == "denied"

        # Attempt to promote a denied proposal must fail
        promote_result = await bridge.handle_promote_skill_version(
            {"proposal_id": proposal_id}, None
        )
        assert "error" in promote_result
        assert promote_result["error"]["code"] == -32603
