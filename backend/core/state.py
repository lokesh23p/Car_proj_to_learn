"""DiagnosticState — the single source of truth passed between LangGraph nodes.

Every agent reads from and returns this TypedDict. No agent may mutate global
state, return raw text, or bypass ``audit_log``. See CLAUDE.md §9 and the
``langgraph-agents`` skill for the architectural rules.
"""
from __future__ import annotations

from typing import Any, Literal, TypedDict

Severity = Literal["info", "warning", "critical"]
RulTrend = Literal["stable", "degrading", "critical", "insufficient_data"]
NextAgent = Literal[
    "supervisor",
    "scan",
    "diagnostic",
    "troubleshoot",
    "sensor",
    "knowledge",
    "rul",
    "waiting_human",
    "END",
]


class DTC(TypedDict, total=False):
    """A diagnostic trouble code as decoded from OBD-II Mode 03 / 07 / 0A."""

    code: str           # e.g. "P0301"
    description: str
    severity: Severity
    pending: bool       # True if read from Mode 07
    permanent: bool     # True if read from Mode 0A


class SensorReading(TypedDict, total=False):
    """A single sample from an OBD-II PID or CAN signal."""

    pid: str            # e.g. "0C"
    name: str           # e.g. "rpm"
    value: float
    unit: str
    timestamp: float    # epoch seconds


class AnomalyFlag(TypedDict, total=False):
    """A statistical anomaly detected by the sensor agent."""

    sensor: str
    method: Literal["threshold", "zscore", "isolation_forest"]
    score: float
    value: float
    expected_range: tuple[float, float]
    timestamp: float


class Diagnosis(TypedDict, total=False):
    """A candidate root-cause hypothesis with confidence and evidence."""

    id: str
    summary: str
    root_cause_part_uid: str | None
    affected_part_uids: list[str]       # all part UIDs implicated by this diagnosis
    confidence: float                # 0.0 .. 1.0
    evidence: list[str]
    alternatives: list[dict[str, Any]]
    recommended_action: str
    safety_critical: bool
    safety_context: list[str]        # critical-anomaly warnings built by diagnostic agent


class _RepairStepRequired(TypedDict):
    """Fields that every RepairStep must provide."""

    part_uids: list[str]
    instruction: str
    index: int


class RepairStep(_RepairStepRequired, total=False):
    """One step in a repair / troubleshooting procedure."""

    tools: list[str]
    torque_nm: float | None
    warning: str | None
    estimated_minutes: int
    outcome: str | None
    outcome_details: str | None
    blocked: bool
    replanned_from_step: int
    replan_reason: str
    motion: list[dict[str, Any]]


class FeedbackEntry(TypedDict, total=False):
    """Technician feedback on a diagnosis."""

    diagnosis_id: str
    rating: int                      # 1..5
    correction: str | None
    timestamp: float


class RulEstimate(TypedDict, total=False):
    """Remaining Useful Life estimate for one instrumented component."""

    part_uid: str
    component: str
    subsystem: str
    health_score: float
    rul_hours: int
    confidence: float
    degradation_trend: RulTrend
    next_service_recommendation: str
    model: str


class AuditEntry(TypedDict, total=False):
    """One row of the per-session audit log."""

    timestamp: float
    agent: str
    action: str
    inputs: dict[str, Any]
    outputs: dict[str, Any]


class DiagnosticState(TypedDict, total=False):
    """The full state object threaded through every LangGraph node.

    Marked ``total=False`` so partial updates don't trip TypedDict checks —
    LangGraph reducers are expected to merge field-by-field.
    """

    # ── chat history ────────────────────────────────────────────
    messages: list[dict[str, Any]]

    # ── session identity ────────────────────────────────────────
    session_id: str
    vin: str
    make: str
    model: str
    year: int
    vehicle_profile_id: str

    # ── telemetry ───────────────────────────────────────────────
    dtc_codes: list[DTC]
    sensor_readings: list[SensorReading]
    sensor_history: list[SensorReading]
    anomaly_flags: list[AnomalyFlag]

    # ── reasoning output ────────────────────────────────────────
    diagnoses: list[Diagnosis]
    selected_part_uid: str | None
    repair_steps: list[RepairStep]
    active_repair_diagnosis_id: str | None
    repair_replans: list[dict[str, Any]]
    feedback_history: list[FeedbackEntry]
    rul_estimates: list[RulEstimate]
    rul_last_updated: float | None

    # ── control flow ────────────────────────────────────────────
    next_agent: NextAgent
    iteration: int
    audit_log: list[AuditEntry]

    # ── 3D bridge commands queued by agents, drained by bridge ──
    # Agents append dicts like {"method": "highlight_parts", "params": {...}}.
    # The bridge's _drain_pending_commands() pops the list and forwards each
    # command to the client over WebSocket. Must be in the TypedDict so
    # LangGraph tracks it through the channel state between nodes.
    pending_commands: list[dict[str, Any]]

    # ── episodic KG trace linkage (bridge-managed) ───────────────
    # Maps diagnosis_id → {trace_id, primary_dtc, root_cause_part_uid, dtc_codes}.
    # Written by bridge._maybe_write_traces() after each engine invoke.
    # Used by handle_feedback to look up the trace for Bayesian updates.
    diagnosis_traces: dict[str, dict[str, Any]]


def empty_state(session_id: str) -> DiagnosticState:
    """Build a fresh DiagnosticState with required fields populated.

    Args:
        session_id: Unique identifier for the diagnostic session.

    Returns:
        A DiagnosticState with empty collections and ``next_agent='supervisor'``.
    """
    return DiagnosticState(
        messages=[],
        session_id=session_id,
        dtc_codes=[],
        sensor_readings=[],
        sensor_history=[],
        anomaly_flags=[],
        diagnoses=[],
        selected_part_uid=None,
        repair_steps=[],
        repair_replans=[],
        feedback_history=[],
        rul_estimates=[],
        rul_last_updated=None,
        next_agent="supervisor",
        iteration=0,
        audit_log=[],
        pending_commands=[],
        diagnosis_traces={},
    )
