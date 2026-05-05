"""AutoDiag MCP servers package.

Exposes three FastMCP servers that agents discover at startup via
:func:`build_mcp_tool_registry`. Each server can also run standalone as a
subprocess MCP provider for external callers (Claude Desktop, other agents).

Servers:
- ``manuals_server`` — search_manual, search_diagram, get_torque_specs, search_tsb
- ``parts_server``   — search_parts, cross_reference
- ``history_server`` — search_cases, log_repair

Usage in engine initialization::

    from backend.mcp_servers import build_mcp_tool_registry
    tools = build_mcp_tool_registry()
    engine = build_diagnostic_engine(llm_router=router, tools=tools)
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)


def build_mcp_tool_registry(
    rag_fixtures_path: Any | None = None,
    rag_corpus: dict[str, Any] | None = None,
    parts_assets_root: Any | None = None,
    parts_maps: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the tool registry populated with MCP-server-backed callables.

    Returns a dict that can be passed directly as ``tools=`` to
    :func:`backend.core.engine.build_diagnostic_engine`. Each value is the
    Python object (tool class instance or module) that the relevant agent
    calls via ``self.tools.get(...)``.

    Agents that call MCP tools directly (in-process, no subprocess overhead)
    use this registry. The standalone CLI entrypoints in each ``*_server.py``
    module expose the same functionality to external MCP clients over stdio.

    Included entries:
    - ``rag_retriever``    (:class:`~backend.agents.tools.rag_retriever.RagRetriever`)
    - ``dtc_resolver``     (:class:`~backend.agents.tools.dtc_resolver.DtcResolver`)
    - ``obd_scanner``      (:class:`~backend.agents.tools.obd_scanner.ObdScanner`)
    - ``repair_planner``   (:class:`~backend.agents.tools.repair_planner.RepairPlanner`)
    - ``part_context_lookup`` (:class:`~backend.agents.tools.part_context_lookup.PartContextLookup`)
    - ``part_motion_lookup`` (:class:`~backend.agents.tools.part_motion_lookup.PartMotionLookup`)
    - ``part_validation``  (:class:`~backend.agents.tools.part_validation.PartValidation`)
    - ``manuals_server``   (``backend.mcp_servers.manuals_server`` module, for agents
      that call MCP tool functions directly)
    - ``parts_server``     (``backend.mcp_servers.parts_server`` module)
    - ``history_server``   (``backend.mcp_servers.history_server`` module)

    Args:
        rag_fixtures_path: Override path to ``rag_corpus.json``. Passed to the
            manuals server's retriever. Used in tests.
        rag_corpus: Pre-built corpus dict injected directly into the retriever.
            Supersedes ``rag_fixtures_path`` when both are given.
        parts_assets_root: Override the ``client/public/assets/vehicles/`` root
            for the parts server. Used in tests.
        parts_maps: Pre-built ``{vehicle_id: dtc_mesh_map}`` dict injected into
            the parts index. Supersedes ``parts_assets_root`` when both given.

    Returns:
        Dict of tool name → tool object, ready for ``build_diagnostic_engine``.
    """
    from pathlib import Path

    # Import tool classes
    from backend.agents.tools.dtc_resolver import DtcResolver
    from backend.agents.tools.obd_scanner import ObdScanner
    from backend.agents.tools.part_context_lookup import PartContextLookup
    from backend.agents.tools.part_motion_lookup import PartMotionLookup
    from backend.agents.tools.part_validation import PartValidation
    from backend.agents.tools.rag_retriever import RagRetriever
    from backend.agents.tools.repair_planner import RepairPlanner

    # Import MCP server modules and initialize their module-level state
    from backend.mcp_servers import history_server, manuals_server, parts_server

    # Initialize manuals server retriever
    manuals_server.init_retriever(
        fixtures_path=Path(rag_fixtures_path) if rag_fixtures_path else None,
        preloaded_corpus=rag_corpus,
    )

    # Initialize parts server index
    parts_server.init_parts_index(
        assets_root=Path(parts_assets_root) if parts_assets_root else None,
        preloaded_maps=parts_maps,
    )

    # Shared RagRetriever instance (same corpus as the manuals server)
    retriever = RagRetriever(
        fixtures_path=Path(rag_fixtures_path) if rag_fixtures_path else None,
        preloaded_corpus=rag_corpus,
    )

    dtc_resolver = DtcResolver()
    part_motion_lookup = PartMotionLookup()
    part_validation = PartValidation()
    part_context_lookup = PartContextLookup(
        tools={
            "dtc_resolver": dtc_resolver,
            "part_motion_lookup": part_motion_lookup,
            "part_validation": part_validation,
        }
    )

    registry: dict[str, Any] = {
        "rag_retriever": retriever,
        "dtc_resolver": dtc_resolver,
        "obd_scanner": ObdScanner(),
        "repair_planner": RepairPlanner(),
        "part_motion_lookup": part_motion_lookup,
        "part_validation": part_validation,
        "part_context_lookup": part_context_lookup,
        "manuals_server": manuals_server,
        "parts_server": parts_server,
        "history_server": history_server,
    }

    tool_names = sorted(registry)
    log.info(
        "MCP tool registry built — %d tools: %s",
        len(registry),
        ", ".join(tool_names),
    )
    return registry


def list_mcp_servers() -> list[dict[str, str]]:
    """Return metadata for all registered MCP servers.

    Useful for health checks, startup logging, and external tooling that
    needs to know which MCP servers are available without instantiating
    the full registry.

    Returns:
        List of dicts with ``name``, ``module``, and ``description`` keys.
    """
    return [
        {
            "name": "autodiag-manuals",
            "module": "backend.mcp_servers.manuals_server",
            "tools": "search_manual, search_diagram, get_torque_specs, search_tsb",
            "description": "Service manual RAG — text, diagrams, torque specs, TSBs",
        },
        {
            "name": "autodiag-parts",
            "module": "backend.mcp_servers.parts_server",
            "tools": "search_parts, cross_reference",
            "description": "Part look-up from dtc_mesh_map + OEM cross-reference",
        },
        {
            "name": "autodiag-history",
            "module": "backend.mcp_servers.history_server",
            "tools": "search_cases, log_repair",
            "description": "Repair case history from Episodic KG (Phase 4 stub)",
        },
        {
            "name": "autodiag-obd",
            "module": "backend.mcp_servers.obd_server",
            "tools": "read_vin, read_dtcs, read_pid, read_freeze_frame, get_protocol_info",
            "description": "OBD-II read-only adapter (ELM327 / simulator)",
        },
    ]
