"""Seed ``autodiag_semantic`` with DTC and Component nodes from dtc_mesh_map files.

Discovers all vehicle directories under ``ASSETS_DIR`` that contain a
``dtc_mesh_map.json``, then uses MERGE to idempotently upsert:

- ``:DTC`` nodes (code, description, severity, system)
- ``:Component`` nodes (part_uid, display_name, domain, system, subsystem)
- ``(:DTC)-[:CAUSED_BY {weight, evidence_n, last_updated}]->(:Component)`` edges
- ``:System`` and ``:Domain`` nodes with ``-[:PART_OF]->`` hierarchy

Initial ``CAUSED_BY`` weight is 0.5 (neutral Bayesian prior). Existing weights
are preserved so that re-running the seeder does not overwrite runtime learning.

Usage::

    from backend.knowledge_graph.age_client import AsyncAGEClient
    from backend.knowledge_graph.seeders.semantic_seeder import run

    async with AsyncAGEClient(dsn) as client:
        stats = await run(client)
        print(stats)
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from backend.knowledge_graph.age_client import AsyncAGEClient

logger = logging.getLogger("autodiag.knowledge_graph.seeders.semantic")

GRAPH = "autodiag_semantic"
INITIAL_WEIGHT = 0.5


def _assets_dir() -> Path:
    """Resolve the vehicle assets directory from env, defaulting to the repo layout."""
    raw = os.getenv("ASSETS_DIR", "")
    if raw:
        return Path(raw)
    # Default: repo root → client/public/assets/vehicles
    here = Path(__file__).resolve()
    repo_root = here.parents[4]  # seeders/→knowledge_graph/→backend/→avds-platform/
    return repo_root / "client" / "public" / "assets" / "vehicles"


def _load_dtc_maps() -> list[tuple[str, dict[str, Any]]]:
    """Return list of (asset_id, dtcs_dict) from all discovered dtc_mesh_map.json files.

    Returns:
        List of (asset_id, dtcs) tuples sorted by asset_id for reproducibility.
    """
    assets = _assets_dir()
    results: list[tuple[str, dict[str, Any]]] = []
    if not assets.is_dir():
        logger.warning("ASSETS_DIR not found: %s", assets)
        return results
    for vehicle_dir in sorted(assets.iterdir()):
        map_file = vehicle_dir / "dtc_mesh_map.json"
        if map_file.is_file():
            with map_file.open() as fh:
                data = json.load(fh)
            asset_id = data.get("asset_id", vehicle_dir.name)
            dtcs = data.get("dtcs", {})
            results.append((asset_id, dtcs))
            logger.info("Loaded %d DTCs from %s", len(dtcs), asset_id)
    return results


def _parse_part_uid(part_uid: str) -> dict[str, str]:
    """Derive component metadata from a hierarchical part UID.

    Args:
        part_uid: E.g. ``"PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"``.

    Returns:
        Dict with ``domain``, ``system``, ``subsystem``, ``display_name``.
    """
    segments = part_uid.split(".")
    domain = segments[0] if len(segments) > 0 else ""
    system = segments[1] if len(segments) > 1 else ""
    subsystem = segments[2] if len(segments) > 2 else ""
    # display_name: last two segments, underscore→space, title-case
    tail = segments[-2:] if len(segments) >= 2 else segments
    display_name = " ".join(s.replace("_", " ").title() for s in tail)
    return {
        "domain": domain.lower(),
        "system": system.lower(),
        "subsystem": subsystem.lower(),
        "display_name": display_name,
    }


def _domain_from_system_path(system_path: str) -> str:
    """Extract the top-level domain from a ``domain.system.subsystem`` path.

    Args:
        system_path: E.g. ``"powertrain.engine.ignition"``.

    Returns:
        Domain string, e.g. ``"powertrain"``.
    """
    return system_path.split(".")[0] if system_path else "unknown"


async def _upsert_dtc(client: AsyncAGEClient, code: str, info: dict[str, Any]) -> None:
    await client.execute_cypher(
        GRAPH,
        """
        MERGE (d:DTC {code: $code})
        SET d.description = $description,
            d.severity = $severity,
            d.system = $system
        """,
        params={
            "code": code,
            "description": info.get("description", ""),
            "severity": info.get("severity", "info"),
            "system": info.get("system", ""),
        },
    )


async def _upsert_component(client: AsyncAGEClient, part_uid: str) -> None:
    meta = _parse_part_uid(part_uid)
    await client.execute_cypher(
        GRAPH,
        """
        MERGE (c:Component {part_uid: $part_uid})
        SET c.display_name = $display_name,
            c.domain = $domain,
            c.system = $system,
            c.subsystem = $subsystem
        """,
        params={"part_uid": part_uid, **meta},
    )


async def _upsert_caused_by(
    client: AsyncAGEClient, code: str, part_uid: str, now: float
) -> None:
    # Preserve weight and evidence_n if the edge already exists (Bayesian learning data).
    # last_updated is always refreshed on re-seed — this is intentional for init purposes
    # but does NOT affect recency-based Bayesian queries (those use Outcome timestamps).
    await client.execute_cypher(
        GRAPH,
        """
        MATCH (d:DTC {code: $code})
        MATCH (c:Component {part_uid: $part_uid})
        MERGE (d)-[r:CAUSED_BY]->(c)
        SET r.weight = CASE WHEN r.weight IS NULL THEN $weight ELSE r.weight END,
            r.evidence_n = COALESCE(r.evidence_n, 0),
            r.last_updated = $last_updated
        """,
        params={
            "code": code,
            "part_uid": part_uid,
            "weight": INITIAL_WEIGHT,
            "last_updated": now,
        },
    )


async def _upsert_hierarchy(
    client: AsyncAGEClient, part_uid: str, system_path: str
) -> None:
    """Upsert System + Domain nodes and both PART_OF edges."""
    # Derive human-readable names from the system path
    segments = system_path.split(".")
    system_name = ".".join(segments[:2]) if len(segments) >= 2 else system_path
    domain_name = segments[0] if segments else "unknown"

    # System and Domain nodes
    await client.execute_cypher(
        GRAPH,
        """
        MERGE (s:System {name: $system_name})
        MERGE (dn:Domain {name: $domain_name})
        MERGE (s)-[:PART_OF]->(dn)
        """,
        params={"system_name": system_name, "domain_name": domain_name},
    )
    # Component → System
    await client.execute_cypher(
        GRAPH,
        """
        MATCH (c:Component {part_uid: $part_uid})
        MATCH (s:System {name: $system_name})
        MERGE (c)-[:PART_OF]->(s)
        """,
        params={"part_uid": part_uid, "system_name": system_name},
    )


async def run(client: AsyncAGEClient) -> dict[str, Any]:
    """Seed the ``autodiag_semantic`` graph.

    Args:
        client: Open :class:`AsyncAGEClient` instance.

    Returns:
        Stats dict with keys ``dtc_nodes``, ``component_nodes``,
        ``caused_by_edges``, ``vehicles_processed``.
    """
    maps = _load_dtc_maps()
    if not maps:
        logger.warning("No dtc_mesh_map.json files found — semantic graph not seeded")
        return {"dtc_nodes": 0, "component_nodes": 0, "caused_by_edges": 0, "vehicles_processed": []}

    now = time.time()
    dtc_count = 0
    component_count = 0
    edge_count = 0
    seen_dtcs: set[str] = set()
    seen_parts: set[str] = set()
    vehicles: list[str] = []

    for asset_id, dtcs in maps:
        vehicles.append(asset_id)
        for code, info in dtcs.items():
            # 1. MERGE DTC node
            await _upsert_dtc(client, code, info)
            if code not in seen_dtcs:
                dtc_count += 1
                seen_dtcs.add(code)

            part_uids: list[str] = info.get("part_uids", [])
            system_path: str = info.get("system", "")

            for part_uid in part_uids:
                # 2. MERGE Component node
                await _upsert_component(client, part_uid)
                if part_uid not in seen_parts:
                    component_count += 1
                    seen_parts.add(part_uid)

                # 3. MERGE CAUSED_BY edge
                await _upsert_caused_by(client, code, part_uid, now)
                edge_count += 1

                # 4. MERGE System/Domain hierarchy + Component→System edge
                if system_path:
                    await _upsert_hierarchy(client, part_uid, system_path)

        logger.info("Seeded %s: %d DTCs processed", asset_id, len(dtcs))

    # Count deduplication: edge_count includes cross-vehicle duplicates —
    # report from the graph for accuracy
    actual_edges = await client.count_edge_type(GRAPH, "CAUSED_BY")
    actual_dtcs = await client.count_label(GRAPH, "DTC")
    actual_components = await client.count_label(GRAPH, "Component")

    stats = {
        "dtc_nodes": actual_dtcs,
        "component_nodes": actual_components,
        "caused_by_edges": actual_edges,
        "vehicles_processed": vehicles,
    }
    logger.info("Semantic seeder complete: %s", stats)
    return stats
