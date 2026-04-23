#!/usr/bin/env python3
"""Validate generic_dev_vehicle disassembly JSON against Blender + DTC sources.

Run from repo root:
  python backend/scripts/validate_generic_dev_disassembly.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
DISASM = REPO / "client/public/assets/vehicles/generic_dev_vehicle/disassembly_sequences.json"
PARTS_JSON = REPO / "blender_custom_properties.json"
OBJECTS_MD = REPO / "blender_objects.md"
DTC_MAP = REPO / "client/public/assets/vehicles/generic_dev_vehicle/dtc_mesh_map.json"

SECTION_RE = re.compile(r"^\[([^\]]+)\]")


def _parse_blender_objects_collections() -> dict[str, str]:
    """Map blender_object_name (ROOT line) -> collection label."""
    text = OBJECTS_MD.read_text(encoding="utf-8")
    collection = "unknown"
    name_to_coll: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        m = SECTION_RE.match(stripped)
        if m:
            label = m.group(1)
            # [ROOT] / [child] lines are part rows, not collection headers.
            if label not in ("ROOT", "child"):
                collection = label
            if label == "ROOT":
                pass  # fall through to name extraction
            else:
                continue
        if "[ROOT]" in stripped:
            rest = stripped.split("[ROOT]", 1)[1].strip()
            name = rest.split("(")[0].strip()
            name_to_coll[name] = collection
    return name_to_coll


def _internal_part_uids() -> set[str]:
    name_to_coll = _parse_blender_objects_collections()
    data = json.loads(PARTS_JSON.read_text(encoding="utf-8"))
    internal: set[str] = set()
    for p in data.get("parts", []):
        name = p.get("blender_object_name")
        uid = p.get("part_uid")
        if not name or not uid:
            continue
        coll = name_to_coll.get(str(name).strip())
        if coll and coll != "CarBody":
            internal.add(uid)
    return internal


def _dtc_internal_primaries(internal_uids: set[str]) -> set[str]:
    dtc = json.loads(DTC_MAP.read_text(encoding="utf-8"))
    prim: set[str] = set()
    for entry in dtc.get("dtcs", {}).values():
        p = entry.get("primary_part_uid")
        if isinstance(p, str) and p.strip() in internal_uids:
            prim.add(p.strip())
    return prim


def main() -> int:
    valid_uids = {p["part_uid"] for p in json.loads(PARTS_JSON.read_text(encoding="utf-8")).get("parts", []) if p.get("part_uid")}
    internal = _internal_part_uids()
    doc = json.loads(DISASM.read_text(encoding="utf-8"))

    errors: list[str] = []
    if doc.get("asset_id") != "generic_dev_vehicle":
        errors.append("asset_id must be generic_dev_vehicle")

    sequences = doc.get("sequences") or {}
    required_keys = {
        "spark_plug_cyl1",
        "spark_plug_cyl2",
        "spark_plug_cyl3",
        "spark_plug_cyl4",
        "air_filter_replacement",
    }
    missing_keys = required_keys - set(sequences.keys())
    if missing_keys:
        errors.append(f"Missing required sequence keys: {sorted(missing_keys)}")

    for key, seq in sequences.items():
        for i, step in enumerate(seq.get("steps") or [], start=1):
            if step.get("index") != i:
                errors.append(f"{key}: step index mismatch at position {i}")
            axis = step.get("removal_axis")
            if axis is None:
                errors.append(f"{key} step {i}: missing removal_axis")
            elif sum(float(x) ** 2 for x in axis) == 0:
                errors.append(f"{key} step {i}: removal_axis must be non-zero")
            for uid in step.get("part_uids") or []:
                if uid not in valid_uids:
                    errors.append(f"{key} step {i}: unknown part_uid {uid!r}")

    # RepairPlanner coverage for internal DTC primaries
    from backend.agents.tools.repair_planner import RepairPlanner

    planner = RepairPlanner(assets_root=REPO / "client/public/assets/vehicles")
    primaries = _dtc_internal_primaries(internal)
    for uid in sorted(primaries):
        r = planner.plan(uid, "generic_dev_vehicle")
        if not r.get("ok"):
            errors.append(f"RepairPlanner failed for internal primary {uid}: {r}")

    if errors:
        print("Validation failed:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    print(f"OK — {len(sequences)} sequences, {len(primaries)} internal DTC primaries covered.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
