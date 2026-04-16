"""FastMCP server for part look-up and OEM cross-reference.

Tools:
- ``search_parts``    — retrieve part details (related DTCs + severity) by
  ``part_uid`` from the per-vehicle ``dtc_mesh_map.json`` files.
- ``cross_reference`` — aftermarket part cross-reference (stub for Phase 4;
  will integrate with a parts-catalogue API or embedded DB).

The server builds a reverse index at startup:
``part_uid → [{dtc_code, description, severity, is_primary, vehicle}]``

This index is derived from the same ``dtc_mesh_map.json`` files produced by
the Blender pipeline (see CLAUDE.md §4 and the ``blender-pipeline`` skill).
No database is required — the JSON files are the authoritative source for
the DTC ↔ part_uid relationship.

License: FastMCP (MIT via ``mcp`` package). No GPL contamination.
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

log = logging.getLogger(__name__)

mcp = FastMCP("autodiag-parts")

# ── part index ────────────────────────────────────────────────────────────────

# Mapping: part_uid → list of DTC associations across all loaded vehicles.
# Each entry: {dtc_code, description, severity, is_primary, vehicle, system}
_PART_INDEX: dict[str, list[dict[str, Any]]] = {}
_INDEX_BUILT = False


def _default_assets_root() -> Path:
    """Walk up to ``client/public/assets/vehicles``."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "client" / "public" / "assets" / "vehicles"
        if candidate.exists():
            return candidate
    return Path.cwd() / "client" / "public" / "assets" / "vehicles"


def _build_part_index(
    assets_root: Optional[Path] = None,
    preloaded_maps: Optional[dict[str, Any]] = None,
) -> dict[str, list[dict[str, Any]]]:
    """Build a reverse index from dtc_mesh_map files.

    Scans every ``dtc_mesh_map.json`` under ``assets_root`` and constructs a
    ``part_uid → DTC association list`` mapping. Each association records the
    DTC code, human-readable description, severity, whether this part is the
    primary suspect, the vehicle profile ID, and the OBD system path.

    Args:
        assets_root: Directory containing per-vehicle subdirectories with
            ``dtc_mesh_map.json`` files. Defaults to the project-relative
            ``client/public/assets/vehicles/``.
        preloaded_maps: Dict of ``{vehicle_id: dtc_mesh_map_dict}`` for
            tests that want to inject data without touching the filesystem.

    Returns:
        The populated index, also stored at module scope.
    """
    global _PART_INDEX, _INDEX_BUILT
    index: dict[str, list[dict[str, Any]]] = {}

    if preloaded_maps is not None:
        maps_to_process = preloaded_maps.items()
    else:
        root = assets_root or _default_assets_root()
        maps_to_process = []  # type: ignore[assignment]
        for map_file in root.glob("*/dtc_mesh_map.json"):
            vehicle_id = map_file.parent.name
            try:
                data = json.loads(map_file.read_text(encoding="utf-8"))
                maps_to_process.append((vehicle_id, data))  # type: ignore[attr-defined]
            except Exception as exc:  # noqa: BLE001
                log.warning("parts: failed to load %s: %s", map_file, exc)

    for vehicle_id, dtc_map in maps_to_process:
        dtcs: dict[str, Any] = dtc_map.get("dtcs", {})
        for dtc_code, entry in dtcs.items():
            description = entry.get("description", "")
            severity = entry.get("severity", "info")
            system = entry.get("system", "")
            primary = entry.get("primary_part_uid", "")
            for part_uid in entry.get("part_uids", []):
                assoc: dict[str, Any] = {
                    "dtc_code": dtc_code,
                    "description": description,
                    "severity": severity,
                    "is_primary": part_uid == primary,
                    "vehicle": vehicle_id,
                    "system": system,
                }
                index.setdefault(part_uid, []).append(assoc)

    _PART_INDEX = index
    _INDEX_BUILT = True
    log.info(
        "parts index built: %d unique part_uids across %d entries",
        len(index),
        sum(len(v) for v in index.values()),
    )
    return index


def init_parts_index(
    assets_root: Optional[Path] = None,
    preloaded_maps: Optional[dict[str, Any]] = None,
) -> None:
    """Initialize (or re-initialize) the module-level parts index.

    Args:
        assets_root: Override the default ``client/public/assets/vehicles/``
            root. Ignored when ``preloaded_maps`` is given.
        preloaded_maps: Inject a ``{vehicle_id: dtc_mesh_map}`` dict for
            tests. When provided, ``assets_root`` is ignored entirely.
    """
    _build_part_index(assets_root=assets_root, preloaded_maps=preloaded_maps)


def _require_index() -> dict[str, list[dict[str, Any]]]:
    """Return the index, building it lazily on first access."""
    if not _INDEX_BUILT:
        _build_part_index()
    return _PART_INDEX


# ── tools ─────────────────────────────────────────────────────────────────────


@mcp.tool()
def search_parts(part_uid: str) -> dict[str, Any]:
    """Look up part details from the vehicle dtc_mesh_map index.

    Returns all DTC associations for the given part across every vehicle
    that has been indexed. The ``associations`` list is sorted so primary
    suspects (``is_primary=True``) come first, then by severity
    (critical → warning → info).

    Args:
        part_uid: Hierarchical part identifier following the AutoDiag schema,
            e.g. ``"PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1"``.

    Returns:
        Dict with keys:
        - ``part_uid`` (str)
        - ``found`` (bool) — False when not in any loaded dtc_mesh_map
        - ``associations`` (list) — each item has ``dtc_code``, ``description``,
          ``severity``, ``is_primary``, ``vehicle``, ``system``
        - ``vehicles`` (list[str]) — deduplicated vehicle IDs this part appears in
        - ``primary_dtcs`` (list[str]) — DTCs for which this part is the top suspect
    """
    index = _require_index()
    associations = index.get(part_uid, [])

    if not associations:
        return {
            "part_uid": part_uid,
            "found": False,
            "associations": [],
            "vehicles": [],
            "primary_dtcs": [],
        }

    _SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
    sorted_assocs = sorted(
        associations,
        key=lambda a: (
            not a.get("is_primary", False),
            _SEVERITY_ORDER.get(a.get("severity", "info"), 9),
        ),
    )
    vehicles = sorted({a["vehicle"] for a in sorted_assocs})
    primary_dtcs = [
        a["dtc_code"] for a in sorted_assocs if a.get("is_primary", False)
    ]

    return {
        "part_uid": part_uid,
        "found": True,
        "associations": sorted_assocs,
        "vehicles": vehicles,
        "primary_dtcs": primary_dtcs,
    }


@mcp.tool()
def cross_reference(oem_part_number: str) -> list[dict[str, Any]]:
    """Find aftermarket cross-references for an OEM part number.

    Stub implementation for Phase 4. In production this will query an embedded
    parts-catalogue database (e.g. ACES/PIES format) or an external parts API.
    The return shape is stable — callers can rely on the key names today.

    Args:
        oem_part_number: OEM part number string, e.g. ``"90919-01253"``
            (Toyota ignition coil).

    Returns:
        List of aftermarket cross-reference dicts, each with keys:
        ``brand``, ``part_number``, ``description``, ``confidence``.
        Returns an empty list in the current stub implementation.
    """
    log.info(
        "cross_reference called for oem_part_number=%s (stub — Phase 4)",
        oem_part_number,
    )
    # Phase 4: integrate ACES/PIES catalogue or external supplier API.
    return []


# ── CLI entrypoint ────────────────────────────────────────────────────────────


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="autodiag-parts-mcp",
        description="AutoDiag parts MCP server (search_parts, cross_reference)",
    )
    parser.add_argument(
        "--assets-root",
        default=None,
        help="Path to client/public/assets/vehicles/ (default: auto-discover)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Logging level (DEBUG, INFO, WARNING, ERROR)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    """CLI entrypoint — build the parts index then run the FastMCP server.

    Args:
        argv: Argument list. Defaults to ``sys.argv[1:]`` when ``None``.
    """
    args = _parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    assets_root = Path(args.assets_root) if args.assets_root else None
    init_parts_index(assets_root=assets_root)
    mcp.run()


if __name__ == "__main__":
    main()
