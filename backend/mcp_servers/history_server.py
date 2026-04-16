"""FastMCP server for repair case history search and outcome logging.

Tools:
- ``search_cases`` — find past :class:`DecisionTrace` nodes from the Episodic
  knowledge graph that match a DTC code + vehicle class (stub until Phase 4
  wires up Apache AGE).
- ``log_repair``   — record the outcome of a completed repair session into the
  Episodic graph so the Bayesian updater and ACE reflector can learn from it
  (stub until Phase 4).

Stub policy: stubs return structurally-correct empty/success responses so
agents and integration tests that call ``search_cases`` or ``log_repair`` do
not crash. The real implementation (Phase 4, ``knowledge_graph/decision_trace.py``
and ``knowledge_graph/bayesian_updater.py``) will replace the stub bodies;
the MCP tool signatures are final.

License: FastMCP (MIT via ``mcp`` package). No GPL contamination.
"""
from __future__ import annotations

import argparse
import json
import logging
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

log = logging.getLogger(__name__)

mcp = FastMCP("autodiag-history")


# ── tools ─────────────────────────────────────────────────────────────────────


@mcp.tool()
def search_cases(dtc_code: str, vehicle_class: str) -> list[dict[str, Any]]:
    """Search past DecisionTrace records matching a DTC code and vehicle class.

    Queries the ``autodiag_episodic`` Apache AGE graph for
    ``(DecisionTrace)-[:AFFECTS]->(Component)`` subgraphs where the DTC
    matches and the vehicle class (make/model family) is compatible. Results
    are ranked by recency and outcome success rate.

    Phase 4 note: This stub returns an empty list. The production body will
    call :func:`backend.knowledge_graph.precedent_retrieval.search_precedents`
    with ``dtc_code`` and ``vehicle_class`` as query parameters.

    Args:
        dtc_code: OBD-II / UDS DTC code, e.g. ``"P0301"``.
        vehicle_class: Vehicle make/model family string used to filter cases,
            e.g. ``"toyota_corolla_e210"``.

    Returns:
        List of DecisionTrace summary dicts. Each entry (when populated) will
        have keys: ``trace_id``, ``dtc_code``, ``vehicle_class``,
        ``root_cause_part_uid``, ``confidence_at_decision``,
        ``outcome_success``, ``timestamp``, ``repair_summary``.
        Returns an empty list in the current stub implementation.
    """
    log.info(
        "search_cases called: dtc_code=%s vehicle_class=%s (stub — Phase 4)",
        dtc_code,
        vehicle_class,
    )
    # Phase 4: query Apache AGE episodic graph via knowledge_graph.precedent_retrieval
    return []


@mcp.tool()
def log_repair(session_id: str, outcome: dict[str, Any]) -> bool:
    """Record a completed repair outcome into the Episodic knowledge graph.

    Creates or updates a ``DecisionTrace`` node linked to the affected
    ``Component`` nodes and appended with an ``Outcome`` node reflecting
    technician confirmation / correction. The Bayesian updater and ACE
    reflector consume these records in Phase 4.

    Phase 4 note: This stub logs the call and returns ``True``. The
    production body will call
    :func:`backend.knowledge_graph.decision_trace.create_decision_trace`
    and :func:`backend.knowledge_graph.bayesian_updater.update_on_confirmation`.

    Args:
        session_id: The diagnostic session UUID, e.g.
            ``"3f2a1b4c-…"``.
        outcome: Dict describing the repair result. Expected keys:
            - ``dtc_codes`` (list[str]) — DTCs that were addressed
            - ``root_cause_part_uid`` (str | None) — confirmed root cause
            - ``repair_successful`` (bool) — did the repair resolve the issue?
            - ``technician_correction`` (str | None) — free-text override
            - ``vehicle_profile_id`` (str)

    Returns:
        ``True`` on success, ``False`` on failure. Always ``True`` in the
        current stub implementation.
    """
    log.info(
        "log_repair called: session_id=%s outcome=%s (stub — Phase 4)",
        session_id,
        json.dumps(outcome, default=str)[:200],
    )
    # Phase 4: persist to Apache AGE episodic graph and trigger Bayesian update
    return True


# ── CLI entrypoint ────────────────────────────────────────────────────────────


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="autodiag-history-mcp",
        description="AutoDiag repair history MCP server (search_cases, log_repair)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Logging level (DEBUG, INFO, WARNING, ERROR)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    """CLI entrypoint — run the FastMCP history server.

    Args:
        argv: Argument list. Defaults to ``sys.argv[1:]`` when ``None``.
    """
    args = _parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    mcp.run()


if __name__ == "__main__":
    main()
