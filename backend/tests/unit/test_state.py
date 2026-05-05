"""Unit tests for backend.core.state — DiagnosticState shape and helpers."""
from __future__ import annotations

from typing import get_type_hints

import pytest

from backend.core.state import (
    AnomalyFlag,
    AuditEntry,
    Diagnosis,
    DiagnosticState,
    DTC,
    FeedbackEntry,
    RepairStep,
    RulEstimate,
    SensorReading,
    empty_state,
)


REQUIRED_FIELDS = {
    "messages",
    "session_id",
    "vin",
    "make",
    "model",
    "year",
    "vehicle_profile_id",
    "dtc_codes",
    "sensor_readings",
    "sensor_history",
    "anomaly_flags",
    "diagnoses",
    "selected_part_uid",
    "repair_steps",
    "feedback_history",
    "rul_estimates",
    "rul_last_updated",
    "next_agent",
    "audit_log",
}


class TestDiagnosticStateSchema:
    def test_all_required_fields_present(self) -> None:
        hints = set(get_type_hints(DiagnosticState).keys())
        missing = REQUIRED_FIELDS - hints
        assert not missing, f"DiagnosticState missing fields: {missing}"

    def test_total_is_false(self) -> None:
        assert DiagnosticState.__total__ is False, (
            "DiagnosticState must be total=False so partial updates merge cleanly"
        )

    def test_iteration_field_present(self) -> None:
        assert "iteration" in get_type_hints(DiagnosticState)


class TestEmptyState:
    def test_returns_dict_like(self) -> None:
        s = empty_state("sess-1")
        assert isinstance(s, dict)

    def test_session_id_propagated(self) -> None:
        s = empty_state("sess-xyz")
        assert s["session_id"] == "sess-xyz"

    def test_collections_initialized_empty(self) -> None:
        s = empty_state("sess-1")
        assert s["messages"] == []
        assert s["dtc_codes"] == []
        assert s["sensor_readings"] == []
        assert s["sensor_history"] == []
        assert s["anomaly_flags"] == []
        assert s["diagnoses"] == []
        assert s["repair_steps"] == []
        assert s["feedback_history"] == []
        assert s["rul_estimates"] == []
        assert s["rul_last_updated"] is None
        assert s["audit_log"] == []

    def test_default_routing_is_supervisor(self) -> None:
        assert empty_state("s")["next_agent"] == "supervisor"

    def test_iteration_starts_at_zero(self) -> None:
        assert empty_state("s")["iteration"] == 0

    def test_selected_part_uid_is_none(self) -> None:
        assert empty_state("s")["selected_part_uid"] is None


class TestSubTypedDicts:
    def test_dtc_accepts_minimal_shape(self) -> None:
        d: DTC = {"code": "P0301", "description": "misfire", "severity": "warning", "pending": False}
        assert d["code"] == "P0301"

    def test_sensor_reading_accepts_minimal_shape(self) -> None:
        r: SensorReading = {"pid": "0C", "name": "rpm", "value": 850.0, "unit": "rpm", "timestamp": 1.0}
        assert r["value"] == 850.0

    def test_diagnosis_confidence_in_unit_interval(self) -> None:
        diag: Diagnosis = {"id": "d1", "summary": "x", "confidence": 0.87, "evidence": [], "alternatives": []}
        assert 0.0 <= diag["confidence"] <= 1.0

    def test_audit_entry_shape(self) -> None:
        e: AuditEntry = {"timestamp": 1.0, "agent": "diagnostic", "action": "diagnose", "inputs": {}, "outputs": {}}
        assert e["agent"] == "diagnostic"

    def test_repair_step_shape(self) -> None:
        s: RepairStep = {"step_number": 1, "description": "remove cover", "expected_outcome": "cover off"}
        assert s["step_number"] == 1

    def test_feedback_entry_shape(self) -> None:
        f: FeedbackEntry = {"diagnosis_id": "d1", "rating": 5, "correction": None, "timestamp": 1.0}
        assert f["rating"] == 5

    def test_anomaly_flag_shape(self) -> None:
        a: AnomalyFlag = {"sensor": "rpm", "method": "zscore", "score": 4.2, "value": 9000.0, "expected_range": (700.0, 6500.0), "timestamp": 1.0}
        assert a["method"] == "zscore"

    def test_rul_estimate_shape(self) -> None:
        estimate: RulEstimate = {
            "part_uid": "PWR.ELEC.BATTERY",
            "component": "Battery / Alternator",
            "subsystem": "electrical",
            "health_score": 0.82,
            "rul_hours": 420,
            "confidence": 0.86,
            "degradation_trend": "stable",
            "next_service_recommendation": "Monitor charging voltage during next scan",
            "model": "heuristic_weibull_proxy",
        }
        assert estimate["model"] == "heuristic_weibull_proxy"


class TestStateMutation:
    def test_appending_dtc_does_not_clobber_other_fields(self) -> None:
        s = empty_state("s")
        s["dtc_codes"].append({"code": "P0301", "description": "misfire", "severity": "warning", "pending": False})
        assert len(s["dtc_codes"]) == 1
        assert s["audit_log"] == []           # unaffected
        assert s["next_agent"] == "supervisor"

    @pytest.mark.parametrize(
        "agent",
        [
            "supervisor",
            "scan",
            "diagnostic",
            "troubleshoot",
            "sensor",
            "knowledge",
            "rul",
            "waiting_human",
            "END",
        ],
    )
    def test_next_agent_accepts_all_valid_values(self, agent: str) -> None:
        s = empty_state("s")
        s["next_agent"] = agent  # type: ignore[typeddict-item]
        assert s["next_agent"] == agent
