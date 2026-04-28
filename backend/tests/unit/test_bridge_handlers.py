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
