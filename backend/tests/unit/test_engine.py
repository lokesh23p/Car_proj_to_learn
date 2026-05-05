"""Unit tests for backend.core.engine routing helpers."""
from __future__ import annotations

from langgraph.graph import END

from backend.core.engine import route_from_state
from backend.core.state import empty_state


def test_route_from_state_routes_scan_node() -> None:
    state = empty_state("sess-engine-scan")
    state["next_agent"] = "scan"  # type: ignore[typeddict-item]
    assert route_from_state(state) == "scan"


def test_route_from_state_routes_rul_node() -> None:
    state = empty_state("sess-engine-rul")
    state["next_agent"] = "rul"  # type: ignore[typeddict-item]
    assert route_from_state(state) == "rul"


def test_route_from_state_waiting_human_is_terminal() -> None:
    state = empty_state("sess-engine-human")
    state["next_agent"] = "waiting_human"  # type: ignore[typeddict-item]
    assert route_from_state(state) == END
