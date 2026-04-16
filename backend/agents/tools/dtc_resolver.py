"""DTC → part_uid resolver tool.

Loads each vehicle's ``dtc_mesh_map.json`` lazily and answers
``resolve(dtc_code, vehicle_profile_id)`` with the affected ``part_uid`` set,
severity, description, and the DTCs the lookup is known to co-occur with.

Prefix fallback: when the exact code is missing, the resolver scans the map
for codes sharing the first three characters (``P03``, ``P02``, ``C00`` …).
Those codes belong to the same OBD-II system class, so unioning their parts
gives the agent a useful "system-level" guess rather than nothing. The
return value is flagged ``inferred=True`` so callers can lower confidence.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from backend.core.interfaces.tool_interface import ToolInterface

logger = logging.getLogger("autodiag.tools.dtc_resolver")


def _default_assets_root() -> Path:
    """Walk up the source tree to ``client/public/assets/vehicles``."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "client" / "public" / "assets" / "vehicles"
        if candidate.exists():
            return candidate
    return Path.cwd()


class DtcResolver(ToolInterface):
    """Resolve OBD-II / UDS DTC codes to candidate parts via per-vehicle JSON."""

    name = "dtc_resolver"
    description = (
        "Look up a DTC code in the active vehicle's dtc_mesh_map.json and return "
        "the affected part_uids, severity, description, and any known "
        "co-occurring codes. Falls back to a prefix match (e.g. P03xx) when the "
        "exact code is missing."
    )

    def __init__(
        self,
        assets_root: Path | None = None,
        preloaded_maps: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        super().__init__()
        self._assets_root = assets_root or _default_assets_root()
        self._cache: dict[str, dict[str, Any]] = dict(preloaded_maps or {})

    # ── public API ───────────────────────────────────────────────────

    def resolve(self, dtc_code: str, vehicle_profile_id: str) -> dict[str, Any]:
        """Return a dict describing the candidate parts for one DTC.

        The shape is::

            {
                "ok": bool,
                "code": str,
                "description": str,
                "severity": "info" | "warning" | "critical",
                "system": str,
                "part_uids": list[str],
                "primary_part_uid": str | None,
                "co_occurs_with": list[str],
                "inferred": bool,
                "match_type": "exact" | "prefix" | "none",
            }
        """
        code = dtc_code.strip().upper()
        try:
            mapping = self._load_map(vehicle_profile_id)
        except FileNotFoundError as exc:
            logger.warning("dtc_mesh_map missing for %s: %s", vehicle_profile_id, exc)
            return _miss(code, reason="vehicle map not found")
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("dtc_mesh_map unreadable for %s: %s", vehicle_profile_id, exc)
            return _miss(code, reason=f"map read error: {exc}")

        dtcs = mapping.get("dtcs", {})
        entry = dtcs.get(code)
        if entry:
            return _hit(code, entry, match_type="exact", inferred=False)

        # Prefix fallback — same first three characters share a system class.
        prefix = code[:3]
        sibling_codes = [k for k in dtcs.keys() if k.startswith(prefix) and k != code]
        if sibling_codes:
            merged = _merge_siblings([dtcs[k] for k in sibling_codes])
            merged["_siblings"] = sibling_codes
            return _hit(code, merged, match_type="prefix", inferred=True)

        return _miss(code, reason="no match")

    async def run(self, params: dict[str, Any]) -> dict[str, Any]:
        """ToolInterface entry point. Validates params and dispatches."""
        try:
            code = str(params["dtc_code"])
            profile_id = str(params["vehicle_profile_id"])
        except KeyError as exc:
            return {"ok": False, "error": f"missing param: {exc}"}
        return self.resolve(code, profile_id)

    # ── internals ────────────────────────────────────────────────────

    def _load_map(self, vehicle_profile_id: str) -> dict[str, Any]:
        if vehicle_profile_id not in self._cache:
            path = self._assets_root / vehicle_profile_id / "dtc_mesh_map.json"
            self._cache[vehicle_profile_id] = json.loads(path.read_text(encoding="utf-8"))
        return self._cache[vehicle_profile_id]


# ── pure helpers ─────────────────────────────────────────────────────


def _hit(code: str, entry: dict[str, Any], *, match_type: str, inferred: bool) -> dict[str, Any]:
    return {
        "ok": True,
        "code": code,
        "description": entry.get("description", ""),
        "severity": entry.get("severity", "warning"),
        "system": entry.get("system", ""),
        "part_uids": list(entry.get("part_uids", [])),
        "primary_part_uid": entry.get("primary_part_uid"),
        "co_occurs_with": list(entry.get("co_occurs_with", [])),
        "inferred": inferred,
        "match_type": match_type,
    }


def _miss(code: str, *, reason: str) -> dict[str, Any]:
    return {
        "ok": False,
        "code": code,
        "description": "",
        "severity": "info",
        "system": "",
        "part_uids": [],
        "primary_part_uid": None,
        "co_occurs_with": [],
        "inferred": False,
        "match_type": "none",
        "error": reason,
    }


def _merge_siblings(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Union part lists and pick the most severe label among siblings."""
    severity_rank = {"info": 0, "warning": 1, "critical": 2}
    merged_parts: list[str] = []
    seen: set[str] = set()
    co: list[str] = []
    co_seen: set[str] = set()
    severity = "info"
    system = ""
    description = ""
    primary: str | None = None
    for e in entries:
        for p in e.get("part_uids", []):
            if p not in seen:
                seen.add(p)
                merged_parts.append(p)
        for c in e.get("co_occurs_with", []):
            if c not in co_seen:
                co_seen.add(c)
                co.append(c)
        if severity_rank.get(e.get("severity", "info"), 0) > severity_rank.get(severity, 0):
            severity = e.get("severity", "info")
        if not system:
            system = e.get("system", "")
        if not description:
            description = e.get("description", "")
        if primary is None:
            primary = e.get("primary_part_uid")
    return {
        "description": f"system-level inference ({len(entries)} sibling DTCs)",
        "severity": severity,
        "system": system,
        "part_uids": merged_parts,
        "primary_part_uid": primary,
        "co_occurs_with": co,
    }
