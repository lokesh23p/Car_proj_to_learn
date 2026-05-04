# backend/knowledge_graph/reflector.py
"""ACE Reflector — pattern detection over DecisionTrace + Outcome data.

Queries autodiag_episodic to find (DTC, vehicle_class) clusters that have
accumulated MIN_EVIDENCE outcomes.  Emits ReflectionProposal dicts consumed
by the Curator (Phase 3).

Rule: never run on fewer than MIN_EVIDENCE outcomes per pattern.
"""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from backend.knowledge_graph.age_client import AsyncAGEClient

logger = logging.getLogger("autodiag.knowledge_graph.reflector")

MIN_EVIDENCE = 3  # minimum outcomes per pattern before reflecting
_EPISODIC = "autodiag_episodic"
_PROCEDURAL = "autodiag_procedural"


@dataclass
class ReflectionProposal:
    """A proposed change derived from pattern analysis.

    Attributes:
        proposal_id: Unique ID (``"prop-<12hex>"``).
        dtc_pattern: DTC code that anchors the pattern, e.g. ``"P0301"``.
        vehicle_class: ``"{make}/{model}"`` string, e.g. ``"Toyota/Corolla"``.
        evidence_count: Total outcomes observed for this pattern.
        confirmation_rate: Fraction of outcomes that were 'confirmed'.
        denial_rate: Fraction of outcomes that were 'denied'.
        supporting_trace_ids: IDs of the traces that contributed.
        proposed_change: Human-readable description of the suggested change.
        created_at: Unix timestamp of proposal creation.
    """

    proposal_id: str
    dtc_pattern: str
    vehicle_class: str
    evidence_count: int
    confirmation_rate: float
    denial_rate: float
    supporting_trace_ids: list[str]
    proposed_change: str
    created_at: float = field(default_factory=time.time)
