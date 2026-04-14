---
name: langgraph-agents
description: >
  LangGraph multi-agent patterns for AutoDiag. Load this skill when working on
  backend/agents/, backend/core/engine.py, backend/core/state.py, or any code
  that builds the StateGraph, routes between specialists, or implements the
  human-in-loop confidence gate. Covers the DiagnosticState TypedDict schema,
  supervisor routing, ReAct loop for the diagnostic agent, and the 0.85/0.65
  thresholds for auto-act vs human gate vs escalate.
---

# langgraph-agents — Multi-Agent Architecture

## When to use this skill

- `backend/agents/**` (supervisor, diagnostic, troubleshoot, sensor, knowledge)
- `backend/core/engine.py` — StateGraph builder
- `backend/core/state.py` — DiagnosticState TypedDict
- `backend/core/interfaces/agent_interface.py`
- Any change to routing, confidence thresholds, or audit logging

## Topology

```
                     ┌───────────────┐
                     │  Supervisor   │ ◄────────── Entry node
                     │  (router)     │
                     └───┬─────┬─────┴─────┬─────────┐
                         │     │           │         │
                         ▼     ▼           ▼         ▼
                  ┌────────┐ ┌────────┐ ┌──────┐ ┌─────────┐
                  │Diagnos-│ │Trouble-│ │Sensor│ │Knowledge│
                  │tic     │ │shoot   │ │      │ │         │
                  │(ReAct) │ │(steps) │ │(stat)│ │(RAG)    │
                  └───┬────┘ └───┬────┘ └──┬───┘ └────┬────┘
                      │          │         │          │
                      └──────────┴────┬────┴──────────┘
                                      ▼
                                ┌───────────┐
                                │Supervisor │ ──► END
                                └───────────┘
```

All edges return to the supervisor, which decides END or another hop. Hop
limit: 6. Above that, supervisor must call END with a "max iterations"
status to prevent infinite loops.

## DiagnosticState — the TypedDict

```python
# backend/core/state.py
from __future__ import annotations
from typing import Annotated, Literal, TypedDict
from langgraph.graph.message import add_messages

Severity = Literal["info", "warning", "critical"]

class DTC(TypedDict):
    code: str                       # e.g. "P0301"
    description: str
    severity: Severity
    pending: bool

class SensorReading(TypedDict):
    pid: str                        # e.g. "0C"
    name: str                       # e.g. "rpm"
    value: float
    unit: str
    timestamp: float                # epoch seconds

class Diagnosis(TypedDict):
    id: str
    summary: str
    root_cause_part_uid: str | None
    confidence: float               # 0.0 .. 1.0
    evidence: list[str]             # citations + reasoning trace
    alternatives: list[dict]        # top-3 if confidence < 0.85
    recommended_action: str

class FeedbackEntry(TypedDict):
    diagnosis_id: str
    rating: int                     # 1..5
    correction: str | None
    timestamp: float

class AuditEntry(TypedDict):
    timestamp: float
    agent: str
    action: str
    inputs: dict
    outputs: dict

class DiagnosticState(TypedDict, total=False):
    # ── chat ────────────────────────────────────────────────
    messages: Annotated[list, add_messages]

    # ── session ─────────────────────────────────────────────
    session_id: str
    vin: str
    make: str
    model: str
    year: int
    vehicle_profile_id: str

    # ── telemetry ───────────────────────────────────────────
    dtc_codes: list[DTC]
    sensor_readings: list[SensorReading]
    sensor_history: list[SensorReading]
    anomaly_flags: list[dict]

    # ── reasoning ───────────────────────────────────────────
    diagnoses: list[Diagnosis]
    selected_part_uid: str | None
    repair_steps: list[dict]
    feedback_history: list[FeedbackEntry]

    # ── control ─────────────────────────────────────────────
    next_agent: Literal[
        "supervisor", "diagnostic", "troubleshoot",
        "sensor", "knowledge", "END"
    ]
    iteration: int
    audit_log: list[AuditEntry]
```

> Every agent **must** return a `DiagnosticState`. Never return raw text,
> never mutate global variables, never bypass `audit_log`.

## Supervisor routing logic

The supervisor is a small LLM call with a structured-output schema:

```python
class SupervisorDecision(BaseModel):
    next_agent: Literal["diagnostic", "troubleshoot", "sensor", "knowledge", "END"]
    rationale: str
```

Routing heuristics (from highest priority):

1. `iteration >= 6` → END.
2. `dtc_codes is empty AND sensor_readings is empty` → `END` with prompt to scan.
3. New `dtc_codes` and no `diagnoses` → `diagnostic`.
4. Diagnosis present and `selected_part_uid` set, no `repair_steps` → `troubleshoot`.
5. `anomaly_flags` non-empty and unresolved → `sensor`.
6. User question references a manual / part / spec → `knowledge`.
7. Otherwise → `END`.

The LLM only handles step 6 (semantic intent). Steps 1–5 are deterministic
guards run *before* the LLM call.

## ReAct pattern — diagnostic agent

```
Thought  → Which DTC do I investigate first? Use severity, recency, related_dtcs.
Action   → call tool: kg_query("MATCH (d:DTC{code:$c})-[:CAUSED_BY]->(p) ...")
Obs.     → [{part_uid: PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1, weight: 0.78}, ...]
Thought  → Confidence 0.78 < 0.85 — fetch precedents to refine.
Action   → call tool: precedent_retrieval(dtc="P0301", vehicle="toyota_corolla_2020")
Obs.     → [DecisionTrace#421 (resolved, plug replacement, success), ...]
Thought  → Aggregate: weighted mean → 0.87. Above threshold, propose diagnosis.
Final    → Diagnosis(root_cause_part_uid=..., confidence=0.87, evidence=[...])
```

The ReAct loop uses `langgraph.prebuilt.create_react_agent` with the tools:

- `obd_scanner` — read DTCs / PIDs / VIN
- `dtc_resolver` — DTC → part_uid[]
- `kg_query` — Cypher against AGE
- `precedent_retrieval` — hybrid GraphRAG
- `manual_search` — multimodal RAG
- `sensor_anomaly_check` — threshold / z-score / IForest

Max ReAct iterations: 5. Above that, return whatever diagnosis is in hand
with `confidence = max(current, 0.4)` and let the gate handle it.

## Confidence gate

```python
GATE_AUTO = 0.85
GATE_HUMAN = 0.65

def gate(diagnosis: Diagnosis) -> Literal["auto", "human", "escalate"]:
    c = diagnosis["confidence"]
    if c >= GATE_AUTO:  return "auto"
    if c >= GATE_HUMAN: return "human"
    return "escalate"
```

| Outcome    | Action                                                                          |
|------------|---------------------------------------------------------------------------------|
| `auto`     | Proceed: highlight 3D twin, hand off to troubleshoot agent.                     |
| `human`    | Present top-3 alternatives in chat. Wait for `feedback` or `part_selected` WS.  |
| `escalate` | Mark as novel. Surface to technician with "I'm not sure" + raw evidence.        |

Never auto-act below 0.85 for safety-relevant systems (brakes, steering,
SRS, fuel, HV battery on EVs). The diagnostic agent must classify
`safety_critical: bool` per diagnosis and override the gate to `human`
even at 0.90.

## Agent interface contract

```python
# backend/core/interfaces/agent_interface.py
from abc import ABC, abstractmethod
from backend.core.state import DiagnosticState

class AgentInterface(ABC):
    name: str

    @abstractmethod
    async def execute(self, state: DiagnosticState) -> DiagnosticState:
        """Mutate and return state. Must append to audit_log."""
```

Every concrete agent:

```python
class DiagnosticAgent(AgentInterface):
    name = "diagnostic"

    async def execute(self, state: DiagnosticState) -> DiagnosticState:
        start = time.time()
        ...
        state.setdefault("audit_log", []).append({
            "timestamp": start,
            "agent": self.name,
            "action": "diagnose",
            "inputs": {"dtc_count": len(state.get("dtc_codes", []))},
            "outputs": {"diagnosis_count": len(diagnoses), "max_conf": max_c},
        })
        state["diagnoses"] = state.get("diagnoses", []) + diagnoses
        state["next_agent"] = "supervisor"
        return state
```

## StateGraph wiring

```python
# backend/core/engine.py
from langgraph.graph import StateGraph, END
from backend.core.state import DiagnosticState

def build_engine(agents: dict[str, AgentInterface]) -> StateGraph:
    g = StateGraph(DiagnosticState)
    for name, agent in agents.items():
        g.add_node(name, agent.execute)

    g.set_entry_point("supervisor")

    def route(state: DiagnosticState) -> str:
        nxt = state.get("next_agent", "END")
        return END if nxt == "END" else nxt

    g.add_conditional_edges("supervisor", route, {
        "diagnostic":   "diagnostic",
        "troubleshoot": "troubleshoot",
        "sensor":       "sensor",
        "knowledge":    "knowledge",
        END:            END,
    })
    for specialist in ("diagnostic", "troubleshoot", "sensor", "knowledge"):
        g.add_edge(specialist, "supervisor")

    return g.compile()
```

## Don't

- Don't return text from an agent — return state.
- Don't call `await` on the LLM without a timeout (60s default per CLAUDE.md).
- Don't mutate state between nodes — always return a new dict update.
- Don't skip `audit_log`. Every action is auditable.
- Don't auto-act below 0.85, ever, for any safety-relevant system.
- Don't put deterministic routing inside the supervisor LLM prompt — guard
  with Python first, ask the LLM only for semantic intent.

## References

- State schema: `references/diagnostic_state.md` (planned)
- Routing rules: `references/routing.md` (planned)
- LangGraph 1.1 docs: https://langchain-ai.github.io/langgraph/
- CLAUDE.md §9 — agent architecture overview
