"""Integration tests for the full ACE ACCUMULATE → CURATE → EVOLVE loop.

Uses FakeAGEClient — an in-memory graph store — so all real module code
(reflector, curator, skill_version_manager, ACEScheduler, bridge handlers)
runs against controllable, stateful graph data without live infrastructure.

Scenarios:
  TestFullACELoop:          end-to-end ACCUMULATE → CURATE → EVOLVE
  TestCurationGateFailures: per-gate rejection paths
  TestBridgeHumanReviewFlow: bridge handler chain list → submit → promote
  TestAGEFailurePaths:      behaviour when AGE is unavailable or raises
"""
from __future__ import annotations

import json
import time
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from backend.core.ace_scheduler import ACEScheduler
from backend.core.bridge import (
    SESSION_STORE,
    handle_list_pending_reviews,
    handle_promote_skill_version,
    handle_submit_skill_review,
    set_age_client,
    set_engine,
)
from backend.core.event_bus import EventBus
from backend.knowledge_graph.curator import run_curation
from backend.knowledge_graph.reflector import run_reflection


# ── FakeAGEClient ─────────────────────────────────────────────────────────────


class FakeAGEClient:
    """In-memory AGE graph store for ACE integration tests.

    Routes execute_cypher() calls by unique Cypher keyword patterns to
    in-memory dictionaries.  Writes in one call are visible in subsequent
    calls, enabling full state-machine tests without a live database.

    Routing precedence (checked top-to-bottom):
      CREATE (:PendingProposal  → reflector: persist new proposal
      CREATE (v:SkillVersion    → svm: persist new SkillVersion
      SUPERSEDES                → svm: SUPERSEDES edge (no-op)
      = 'promoted'              → svm: mark proposal promoted
      normalized_status         → reflector: query episodic patterns
      WHERE t.vehicle_class     → svm: calculate_success_rate
      p.curator_reason          → curator: record verdict
      p.technician_id           → bridge: submit_skill_review
      ORDER BY p.created_at     → bridge: list_pending_reviews
      human_approved            → svm: fetch proposal for promotion
      HAS_VERSION + LIMIT 1     → svm: find current SkillVersion
      CAUSED_BY                 → curator gate2
      count(d)                  → curator gate1
      'pending'                 → curator: fetch pending proposals
    """

    def __init__(
        self,
        *,
        semantic_dtcs: frozenset[str] = frozenset(),
        semantic_edge_weights: dict[str, float] | None = None,
        episodic_patterns: list[dict[str, Any]] | None = None,
    ) -> None:
        self._semantic_dtcs: set[str] = set(semantic_dtcs)
        self._semantic_weights: dict[str, float] = dict(semantic_edge_weights or {})
        self._proposals: dict[str, dict[str, Any]] = {}
        self._skill_versions: list[dict[str, Any]] = []
        self._episodic: dict[str, dict[str, Any]] = {}
        for p in (episodic_patterns or []):
            key = f"{p['dtc_code']}:{p['vehicle_class']}"
            self._episodic[key] = p

    # ── seed helpers ──────────────────────────────────────────────────────────

    def seed_proposal(
        self,
        *,
        proposal_id: str,
        dtc_pattern: str,
        vehicle_class: str,
        evidence_count: int,
        confirmation_rate: float,
        denial_rate: float,
        supporting_trace_ids: list[str],
        proposed_change: str = "",
        status: str = "pending",
    ) -> None:
        self._proposals[proposal_id] = {
            "id": proposal_id,
            "dtc_pattern": dtc_pattern,
            "vehicle_class": vehicle_class,
            "evidence_count": evidence_count,
            "confirmation_rate": confirmation_rate,
            "denial_rate": denial_rate,
            "supporting_trace_ids": json.dumps(supporting_trace_ids),
            "proposed_change": proposed_change,
            "created_at": time.time(),
            "status": status,
        }

    def seed_skill_version(
        self,
        *,
        version_id: str,
        skill_name: str,
        version: str,
        created_at: float = 0.0,
    ) -> None:
        self._skill_versions.append(
            {"id": version_id, "skill_name": skill_name, "version": version, "created_at": created_at}
        )

    # ── Cypher router ─────────────────────────────────────────────────────────

    async def execute_cypher(
        self,
        graph: str,
        query: str,
        params: dict[str, Any] | None = None,
        columns: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        params = params or {}
        q = " ".join(query.split())

        # reflector: persist new PendingProposal
        if "CREATE (:PendingProposal" in q:
            self._proposals[params["id"]] = {
                "id": params["id"],
                "dtc_pattern": params.get("dtc_pattern", ""),
                "vehicle_class": params.get("vehicle_class", "unknown"),
                "evidence_count": params.get("evidence_count", 0),
                "confirmation_rate": params.get("confirmation_rate", 0.0),
                "denial_rate": params.get("denial_rate", 0.0),
                "supporting_trace_ids": params.get("trace_ids", "[]"),
                "proposed_change": params.get("proposed_change", ""),
                "created_at": params.get("created_at", 0.0),
                "status": "pending",
            }
            return []

        # svm: persist new SkillVersion
        if "CREATE (v:SkillVersion" in q:
            self._skill_versions.append(
                {
                    "id": params["sv_id"],
                    "skill_name": params.get("skill_name", ""),
                    "version": params.get("version", ""),
                    "success_rate": params.get("success_rate", 0.0),
                    "created_at": params.get("ts", 0.0),
                }
            )
            return []

        # svm: SUPERSEDES edge (structural, no in-memory representation needed)
        if "SUPERSEDES" in q:
            return []

        # svm: mark proposal promoted
        if "= 'promoted'" in q:
            pid = params.get("id", "")
            if pid in self._proposals:
                self._proposals[pid]["status"] = "promoted"
                self._proposals[pid]["promoted_to_version"] = params.get("version", "")
            return []

        # reflector: query episodic patterns for proposal generation
        if "normalized_status" in q:
            return [
                row for row in self._episodic.values()
                if int(row.get("evidence_count", 0)) >= 3
            ]

        # svm: calculate success_rate from episodic outcomes
        if "WHERE t.vehicle_class" in q:
            dtc = params.get("dtc", "")
            vc = params.get("vehicle_class", "")
            row = self._episodic.get(f"{dtc}:{vc}")
            if row:
                return [{"total": int(row.get("evidence_count", 0)), "confirmed": int(row.get("confirmed", 0))}]
            return [{"total": 0, "confirmed": 0}]

        # curator: record curator verdict on proposal
        # Discriminator: curator_gate_failed is only in the SET query, not the list RETURN.
        if "curator_gate_failed" in q:
            pid = params.get("id", "")
            if pid in self._proposals:
                self._proposals[pid]["status"] = params.get("status", "")
                self._proposals[pid]["curator_reason"] = params.get("reason", "")
                self._proposals[pid]["curator_gate_failed"] = params.get("gate_failed")
            return []

        # bridge submit_skill_review: record technician decision
        if "p.technician_id" in q:
            pid = params.get("id", "")
            p = self._proposals.get(pid)
            if p and p.get("status") == "curator_approved":
                p["status"] = params.get("status", "")
                p["technician_id"] = params.get("technician_id", "")
                return [{"id": pid}]
            return []

        # bridge list_pending_reviews: return curator_approved proposals
        if "ORDER BY p.created_at" in q:
            approved = [p for p in self._proposals.values() if p.get("status") == "curator_approved"]
            return sorted(approved, key=lambda p: p.get("created_at", 0.0), reverse=True)

        # svm promote_proposal: fetch human_approved proposal
        if "human_approved" in q:
            pid = params.get("id", "")
            p = self._proposals.get(pid)
            if p and p.get("status") == "human_approved":
                return [p]
            return []

        # svm promote_proposal: find current SkillVersion
        if "HAS_VERSION" in q and "LIMIT 1" in q:
            name = params.get("name", "")
            matched = [sv for sv in self._skill_versions if sv.get("skill_name") == name]
            if matched:
                latest = max(matched, key=lambda sv: sv.get("created_at", 0.0))
                return [{"skill_name": name, "version": latest["version"], "version_id": latest["id"]}]
            return []

        # curator gate2: current CAUSED_BY edge weight
        if "CAUSED_BY" in q:
            code = params.get("code", "")
            if code in self._semantic_weights:
                return [{"weight": self._semantic_weights[code]}]
            return []

        # curator gate1: DTC node exists in semantic graph
        if "count(d)" in q:
            code = params.get("code", "")
            return [{"count": 1 if code in self._semantic_dtcs else 0}]

        # curator run_curation: fetch all pending proposals
        if "'pending'" in q:
            return [p for p in self._proposals.values() if p.get("status") == "pending"]

        return []


# ── shared fixtures ───────────────────────────────────────────────────────────


def _p0301_scenario() -> FakeAGEClient:
    """Standard seed: P0301/Toyota Corolla with 4 outcomes (3 confirmed, 1 denied).

    Confirmation rate 0.75 > current edge weight 0.50 → all 5 curator gates pass.
    Denial rate 0.25 < 0.60 → gate 3 passes even though P0301 is safety-critical.
    """
    return FakeAGEClient(
        semantic_dtcs=frozenset({"P0301"}),
        semantic_edge_weights={"P0301": 0.50},
        episodic_patterns=[
            {
                "dtc_code": "P0301",
                "vehicle_class": "Toyota/Corolla",
                "evidence_count": 4,
                "confirmed": 3,
                "denied": 1,
                "trace_ids": ["trace-1", "trace-2", "trace-3", "trace-4"],
            }
        ],
    )


@pytest.fixture(autouse=True)
def _clean_bridge_globals() -> Any:
    """Restore bridge module globals after every test."""
    SESSION_STORE.clear()
    set_age_client(None, None)
    set_engine(None)
    yield
    SESSION_STORE.clear()
    set_age_client(None, None)
    set_engine(None)


_BUS = EventBus()


# ── 1. TestFullACELoop ────────────────────────────────────────────────────────


class TestFullACELoop:
    @pytest.mark.asyncio
    async def test_reflection_generates_pending_proposal_from_seeded_outcomes(self) -> None:
        fake = _p0301_scenario()

        proposals = await run_reflection(fake)

        assert len(proposals) == 1
        p = proposals[0]
        assert p.dtc_pattern == "P0301"
        assert p.vehicle_class == "Toyota/Corolla"
        assert p.evidence_count == 4
        assert p.confirmation_rate == pytest.approx(0.75)
        assert p.denial_rate == pytest.approx(0.25)
        assert len(p.supporting_trace_ids) == 4
        assert "reinforce" in p.proposed_change.lower() or "increase" in p.proposed_change.lower()
        # Proposal must be persisted in the procedural graph
        assert p.proposal_id in fake._proposals
        assert fake._proposals[p.proposal_id]["status"] == "pending"

    @pytest.mark.asyncio
    async def test_curation_approves_qualifying_non_safety_dominated_proposal(self) -> None:
        fake = _p0301_scenario()
        fake.seed_proposal(
            proposal_id="prop-test-001",
            dtc_pattern="P0301",
            vehicle_class="Toyota/Corolla",
            evidence_count=4,
            confirmation_rate=0.75,
            denial_rate=0.25,
            supporting_trace_ids=["t1", "t2", "t3", "t4"],
            status="pending",
        )

        verdicts = await run_curation(fake)

        assert len(verdicts) == 1
        v = verdicts[0]
        assert v.proposal_id == "prop-test-001"
        assert v.approved is True
        assert v.failed_gate is None
        # Status written back to procedural store
        assert fake._proposals["prop-test-001"]["status"] == "curator_approved"

    @pytest.mark.asyncio
    async def test_full_accumulate_curate_approve_promote_loop(self) -> None:
        """Full ACCUMULATE → CURATE → EVOLVE: episodic outcomes become a new SkillVersion."""
        fake = _p0301_scenario()
        fake.seed_skill_version(
            version_id="sv-v010",
            skill_name="dtc-pattern-analysis",
            version="0.1.0",
            created_at=1.0,
        )
        set_age_client(fake, None)

        # ACCUMULATE: reflector generates proposal from seeded episodic data
        proposals = await run_reflection(fake)
        assert len(proposals) == 1
        proposal_id = proposals[0].proposal_id

        # CURATE: curator evaluates and approves
        verdicts = await run_curation(fake)
        assert verdicts[0].approved is True
        assert fake._proposals[proposal_id]["status"] == "curator_approved"

        # EVOLVE step 1: technician submits approve decision
        submit_result = await handle_submit_skill_review(
            {"proposal_id": proposal_id, "decision": "approve", "technician_id": "tech-01"},
            _BUS,
        )
        assert "error" not in submit_result
        assert submit_result["result"]["status"] == "approved"
        assert fake._proposals[proposal_id]["status"] == "human_approved"

        # EVOLVE step 2: promote to new SkillVersion
        promote_result = await handle_promote_skill_version(
            {"proposal_id": proposal_id},
            _BUS,
        )
        assert "error" not in promote_result
        r = promote_result["result"]
        assert r["skill_name"] == "dtc-pattern-analysis"
        assert r["new_version"] == "0.2.0"
        assert r["success_rate"] == pytest.approx(0.75)
        assert r["new_version_id"]

        # Proposal must be marked promoted
        assert fake._proposals[proposal_id]["status"] == "promoted"
        # New SkillVersion must exist in procedural store
        versions = [sv for sv in fake._skill_versions if sv["skill_name"] == "dtc-pattern-analysis"]
        assert any(sv["version"] == "0.2.0" for sv in versions)

    @pytest.mark.asyncio
    async def test_scheduler_orchestrates_reflection_and_curation_with_real_modules(self) -> None:
        """ACEScheduler drives run_reflection then run_curation using the real module code."""
        fake = _p0301_scenario()
        scheduler = ACEScheduler()
        scheduler._age_client = fake
        scheduler._batch_threshold = 1
        scheduler._status.outcome_counter = 1

        status = await scheduler.run_due_once()

        assert status.last_status == "ok"
        assert status.last_trigger == "batch"
        assert status.last_proposals_count == 1
        assert status.last_curation_status == "ok"
        assert status.last_curated_count == 1
        assert status.last_curator_approved_count == 1
        assert status.last_curator_rejected_count == 0
        assert status.outcome_counter == 0  # reset after run


# ── 2. TestCurationGateFailures ───────────────────────────────────────────────


class TestCurationGateFailures:
    @pytest.mark.asyncio
    async def test_gate1_rejects_dtc_absent_from_semantic_graph(self) -> None:
        fake = FakeAGEClient(semantic_dtcs=frozenset())  # empty — P9999 unknown
        fake.seed_proposal(
            proposal_id="prop-gate1",
            dtc_pattern="P9999",
            vehicle_class="Ford/Focus",
            evidence_count=5,
            confirmation_rate=0.80,
            denial_rate=0.20,
            supporting_trace_ids=["t1", "t2", "t3", "t4", "t5"],
        )

        verdicts = await run_curation(fake)

        assert len(verdicts) == 1
        assert verdicts[0].approved is False
        assert verdicts[0].failed_gate == 1
        assert fake._proposals["prop-gate1"]["status"] == "curator_rejected"

    @pytest.mark.asyncio
    async def test_gate3_rejects_safety_critical_dtc_with_high_denial_rate(self) -> None:
        # No edge weight seeded: gate 2 auto-passes ("no existing edge is always an improvement"),
        # allowing the test to reach gate 3 where P0301's denial_rate >= 0.6 triggers rejection.
        fake = FakeAGEClient(semantic_dtcs=frozenset({"P0301"}))
        fake.seed_proposal(
            proposal_id="prop-gate3",
            dtc_pattern="P0301",  # safety-critical per curator._SAFETY_CRITICAL_DTCS
            vehicle_class="Toyota/Corolla",
            evidence_count=5,
            confirmation_rate=0.20,
            denial_rate=0.75,  # >= 0.60 triggers gate 3 for safety-critical DTC
            supporting_trace_ids=["t1", "t2", "t3", "t4", "t5"],
        )

        verdicts = await run_curation(fake)

        assert verdicts[0].approved is False
        assert verdicts[0].failed_gate == 3
        assert fake._proposals["prop-gate3"]["status"] == "curator_rejected"

    @pytest.mark.asyncio
    async def test_gate5_rejects_proposal_with_insufficient_trace_citations(self) -> None:
        fake = FakeAGEClient(
            semantic_dtcs=frozenset({"P0420"}),
            semantic_edge_weights={"P0420": 0.40},
        )
        fake.seed_proposal(
            proposal_id="prop-gate5",
            dtc_pattern="P0420",
            vehicle_class="Honda/Civic",
            evidence_count=3,
            confirmation_rate=0.80,
            denial_rate=0.20,
            supporting_trace_ids=["only-one"],  # < MIN_EVIDENCE = 3
        )

        verdicts = await run_curation(fake)

        assert verdicts[0].approved is False
        assert verdicts[0].failed_gate == 5
        assert fake._proposals["prop-gate5"]["status"] == "curator_rejected"

    @pytest.mark.asyncio
    async def test_curation_processes_mix_of_approve_and_reject(self) -> None:
        fake = FakeAGEClient(
            semantic_dtcs=frozenset({"P0171"}),
            semantic_edge_weights={"P0171": 0.40},
        )
        # Proposal that passes all gates
        fake.seed_proposal(
            proposal_id="prop-good",
            dtc_pattern="P0171",
            vehicle_class="Toyota/Corolla",
            evidence_count=5,
            confirmation_rate=0.80,
            denial_rate=0.20,
            supporting_trace_ids=["t1", "t2", "t3", "t4", "t5"],
        )
        # Proposal that fails gate 1 (unknown DTC)
        fake.seed_proposal(
            proposal_id="prop-bad",
            dtc_pattern="UNKNOWN",
            vehicle_class="Toyota/Corolla",
            evidence_count=5,
            confirmation_rate=0.80,
            denial_rate=0.20,
            supporting_trace_ids=["t1", "t2", "t3", "t4", "t5"],
        )

        verdicts = await run_curation(fake)

        assert len(verdicts) == 2
        approved = [v for v in verdicts if v.approved]
        rejected = [v for v in verdicts if not v.approved]
        assert len(approved) == 1
        assert len(rejected) == 1
        assert approved[0].proposal_id == "prop-good"
        assert rejected[0].proposal_id == "prop-bad"
        assert fake._proposals["prop-good"]["status"] == "curator_approved"
        assert fake._proposals["prop-bad"]["status"] == "curator_rejected"


# ── 3. TestBridgeHumanReviewFlow ──────────────────────────────────────────────


class TestBridgeHumanReviewFlow:
    @pytest.mark.asyncio
    async def test_list_pending_reviews_returns_only_curator_approved(self) -> None:
        fake = FakeAGEClient()
        fake.seed_proposal(
            proposal_id="prop-approved",
            dtc_pattern="P0301",
            vehicle_class="Toyota/Corolla",
            evidence_count=4,
            confirmation_rate=0.75,
            denial_rate=0.25,
            supporting_trace_ids=["t1", "t2", "t3", "t4"],
            status="curator_approved",
        )
        fake.seed_proposal(
            proposal_id="prop-pending",
            dtc_pattern="P0420",
            vehicle_class="Honda/Civic",
            evidence_count=3,
            confirmation_rate=0.67,
            denial_rate=0.33,
            supporting_trace_ids=["t5", "t6", "t7"],
            status="pending",
        )
        set_age_client(fake, None)

        result = await handle_list_pending_reviews({}, _BUS)

        assert "result" in result
        assert result["result"]["count"] == 1
        proposals = result["result"]["proposals"]
        assert proposals[0]["id"] == "prop-approved"
        assert isinstance(proposals[0]["supporting_trace_ids"], list)

    @pytest.mark.asyncio
    async def test_human_approve_then_promote_creates_new_skill_version(self) -> None:
        fake = FakeAGEClient(
            episodic_patterns=[
                {
                    "dtc_code": "P0171",
                    "vehicle_class": "Toyota/Corolla",
                    "evidence_count": 5,
                    "confirmed": 4,
                    "denied": 1,
                    "trace_ids": ["t1", "t2", "t3", "t4", "t5"],
                }
            ]
        )
        fake.seed_proposal(
            proposal_id="prop-human",
            dtc_pattern="P0171",
            vehicle_class="Toyota/Corolla",
            evidence_count=5,
            confirmation_rate=0.80,
            denial_rate=0.20,
            supporting_trace_ids=["t1", "t2", "t3", "t4", "t5"],
            status="curator_approved",
        )
        fake.seed_skill_version(
            version_id="sv-base",
            skill_name="dtc-pattern-analysis",
            version="1.0.0",
            created_at=1.0,
        )
        set_age_client(fake, None)

        # Technician approves
        submit = await handle_submit_skill_review(
            {"proposal_id": "prop-human", "decision": "approve", "technician_id": "tech-99"},
            _BUS,
        )
        assert submit["result"]["status"] == "approved"
        assert fake._proposals["prop-human"]["status"] == "human_approved"

        # Promote to new SkillVersion
        promote = await handle_promote_skill_version({"proposal_id": "prop-human"}, _BUS)
        assert "error" not in promote
        r = promote["result"]
        assert r["new_version"] == "1.1.0"
        assert r["success_rate"] == pytest.approx(0.80)
        assert fake._proposals["prop-human"]["status"] == "promoted"
        assert any(sv["version"] == "1.1.0" for sv in fake._skill_versions)

    @pytest.mark.asyncio
    async def test_human_deny_proposal_prevents_promotion(self) -> None:
        fake = FakeAGEClient()
        fake.seed_proposal(
            proposal_id="prop-deny",
            dtc_pattern="P0300",
            vehicle_class="Toyota/Corolla",
            evidence_count=4,
            confirmation_rate=0.50,
            denial_rate=0.50,
            supporting_trace_ids=["t1", "t2", "t3", "t4"],
            status="curator_approved",
        )
        set_age_client(fake, None)

        # Technician denies
        deny = await handle_submit_skill_review(
            {"proposal_id": "prop-deny", "decision": "deny", "technician_id": "tech-02"},
            _BUS,
        )
        assert deny["result"]["status"] == "denied"
        assert fake._proposals["prop-deny"]["status"] == "human_denied"

        # Promotion must fail — proposal is not human_approved
        promote = await handle_promote_skill_version({"proposal_id": "prop-deny"}, _BUS)
        assert "error" in promote
        assert fake._proposals["prop-deny"]["status"] == "human_denied"  # unchanged

    @pytest.mark.asyncio
    async def test_submit_review_invalid_decision_returns_error(self) -> None:
        set_age_client(FakeAGEClient(), None)

        result = await handle_submit_skill_review(
            {"proposal_id": "prop-any", "decision": "maybe"},
            _BUS,
        )

        assert "error" in result
        assert result["error"]["code"] == -32602  # INVALID_PARAMS

    @pytest.mark.asyncio
    async def test_submit_review_missing_proposal_id_returns_error(self) -> None:
        set_age_client(FakeAGEClient(), None)

        result = await handle_submit_skill_review({"decision": "approve"}, _BUS)

        assert "error" in result
        assert result["error"]["code"] == -32602

    @pytest.mark.asyncio
    async def test_promote_non_existent_proposal_returns_error(self) -> None:
        set_age_client(FakeAGEClient(), None)

        result = await handle_promote_skill_version({"proposal_id": "ghost-id"}, _BUS)

        assert "error" in result

    @pytest.mark.asyncio
    async def test_submit_review_for_already_reviewed_proposal_returns_error(self) -> None:
        """Proposals not in curator_approved status cannot be re-reviewed."""
        fake = FakeAGEClient()
        fake.seed_proposal(
            proposal_id="prop-already-done",
            dtc_pattern="P0300",
            vehicle_class="Toyota/Corolla",
            evidence_count=4,
            confirmation_rate=0.75,
            denial_rate=0.25,
            supporting_trace_ids=["t1", "t2", "t3", "t4"],
            status="human_approved",  # already past curator_approved
        )
        set_age_client(fake, None)

        result = await handle_submit_skill_review(
            {"proposal_id": "prop-already-done", "decision": "approve"},
            _BUS,
        )

        assert "error" in result


# ── 4. TestAGEFailurePaths ────────────────────────────────────────────────────


class TestAGEFailurePaths:
    @pytest.mark.asyncio
    async def test_list_pending_reviews_returns_empty_when_age_unavailable(self) -> None:
        # _age_client is None (autouse fixture ensures this)
        result = await handle_list_pending_reviews({}, _BUS)

        assert result == {"result": {"count": 0, "proposals": []}}

    @pytest.mark.asyncio
    async def test_submit_skill_review_returns_error_when_age_unavailable(self) -> None:
        result = await handle_submit_skill_review(
            {"proposal_id": "x", "decision": "approve"}, _BUS
        )

        assert "error" in result
        assert result["error"]["code"] == -32603  # INTERNAL_ERROR

    @pytest.mark.asyncio
    async def test_promote_skill_version_returns_error_when_age_unavailable(self) -> None:
        result = await handle_promote_skill_version({"proposal_id": "x"}, _BUS)

        assert "error" in result
        assert result["error"]["code"] == -32603

    @pytest.mark.asyncio
    async def test_scheduler_records_error_when_reflection_raises(self) -> None:
        scheduler = ACEScheduler()
        scheduler._age_client = FakeAGEClient()

        with patch(
            "backend.knowledge_graph.reflector.run_reflection",
            AsyncMock(side_effect=RuntimeError("AGE connection lost")),
        ) as mock_reflect:
            with patch(
                "backend.knowledge_graph.curator.run_curation",
                AsyncMock(return_value=[]),
            ) as mock_curate:
                status = await scheduler.run_now("manual")

        assert status.last_status == "error"
        assert "AGE connection lost" in (status.last_error or "")
        # Curation must NOT run when reflection fails
        mock_curate.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_scheduler_records_curation_error_independently_of_reflection(self) -> None:
        from backend.knowledge_graph.reflector import ReflectionProposal

        fake_proposal = ReflectionProposal(
            proposal_id="prop-fake",
            dtc_pattern="P0301",
            vehicle_class="Toyota/Corolla",
            evidence_count=4,
            confirmation_rate=0.75,
            denial_rate=0.25,
            supporting_trace_ids=["t1", "t2", "t3"],
            proposed_change="Reinforce",
        )
        scheduler = ACEScheduler()
        scheduler._age_client = FakeAGEClient()

        with patch(
            "backend.knowledge_graph.reflector.run_reflection",
            AsyncMock(return_value=[fake_proposal]),
        ):
            with patch(
                "backend.knowledge_graph.curator.run_curation",
                AsyncMock(side_effect=RuntimeError("AGE timeout during curation")),
            ):
                status = await scheduler.run_now("manual")

        # Reflection succeeded, overall status is still "ok"
        assert status.last_status == "ok"
        assert status.last_proposals_count == 1
        # Curation error is recorded on its own field without masking reflection result
        assert status.last_curation_status == "error"
        assert "AGE timeout" in (status.last_curation_error or "")

    @pytest.mark.asyncio
    async def test_partial_pipeline_failure_proposals_remain_in_pending_state(self) -> None:
        """Proposals survive a curation failure that raises during the verdict write.

        Simulates: reflection succeeds and writes pending proposals, then curation
        evaluates gates but loses the AGE connection before it can persist the verdict.
        The proposal must remain in 'pending' state so the next scheduler run can
        re-process it.
        """

        class _FailOnVerdictWrite(FakeAGEClient):
            """Raises once the curator tries to write the verdict back to the graph."""

            async def execute_cypher(
                self,
                graph: str,
                query: str,
                params: dict[str, Any] | None = None,
                columns: list[str] | None = None,
            ) -> list[dict[str, Any]]:
                q = " ".join(query.split())
                if "curator_gate_failed" in q:
                    raise RuntimeError("AGE lost during verdict write")
                return await super().execute_cypher(graph, query, params, columns)

        fake = _FailOnVerdictWrite(
            semantic_dtcs=frozenset({"P0301"}),
            semantic_edge_weights={"P0301": 0.50},
            episodic_patterns=[
                {
                    "dtc_code": "P0301",
                    "vehicle_class": "Toyota/Corolla",
                    "evidence_count": 4,
                    "confirmed": 3,
                    "denied": 1,
                    "trace_ids": ["t1", "t2", "t3", "t4"],
                }
            ],
        )
        set_age_client(fake, None)

        # Reflection succeeds and writes proposals
        proposals = await run_reflection(fake)
        assert len(proposals) == 1
        proposal_id = proposals[0].proposal_id
        assert fake._proposals[proposal_id]["status"] == "pending"

        # Curation evaluates gates (all pass) but raises when writing the verdict
        with pytest.raises(RuntimeError, match="AGE lost during verdict write"):
            await run_curation(fake)

        # Proposal must still be pending — verdict was never written
        assert fake._proposals[proposal_id]["status"] == "pending"


# ── 5. TestOutcomeAccumulation ────────────────────────────────────────────────


class TestOutcomeAccumulation:
    @pytest.mark.asyncio
    async def test_batch_threshold_triggers_full_reflect_curate_pipeline(self) -> None:
        fake = _p0301_scenario()
        scheduler = ACEScheduler()
        scheduler._age_client = fake
        scheduler._batch_threshold = 3

        for _ in range(3):
            scheduler.record_outcome()

        assert scheduler.get_status().outcome_counter == 3

        status = await scheduler.run_due_once()

        assert status.last_trigger == "batch"
        assert status.last_status == "ok"
        # Counter reset after successful run
        assert status.outcome_counter == 0

    @pytest.mark.asyncio
    async def test_outcome_counter_stays_below_threshold_before_trigger(self) -> None:
        scheduler = ACEScheduler()
        scheduler._age_client = FakeAGEClient()
        scheduler._batch_threshold = 5

        for _ in range(4):
            scheduler.record_outcome()

        status = await scheduler.run_due_once()

        assert status.outcome_counter == 4
        assert status.last_status == "idle"

    @pytest.mark.asyncio
    async def test_timer_interval_triggers_reflection_when_elapsed(self) -> None:
        fake = _p0301_scenario()
        scheduler = ACEScheduler()
        scheduler._age_client = fake
        scheduler._interval_seconds = 3600
        scheduler._status.last_run_at = time.time() - 7200  # 2 hours ago

        status = await scheduler.run_due_once()

        assert status.last_trigger == "timer"
        assert status.last_status == "ok"
        assert status.last_proposals_count == 1
