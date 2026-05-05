"""Validate part_motion_catalog.json integrity for all vehicle assets.

Checks:
- Each record has a 3-number removal_axis.
- explosion_distance is numeric.
- part_uid exists in dtc_mesh_map part universe for the same vehicle.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
VEHICLES = REPO / "client" / "public" / "assets" / "vehicles"


def _known_uids(vehicle_dir: Path) -> set[str]:
    known: set[str] = set()
    dtc = vehicle_dir / "dtc_mesh_map.json"
    if dtc.exists():
        data = json.loads(dtc.read_text(encoding="utf-8"))
        for entry in (data.get("dtcs") or {}).values():
            if not isinstance(entry, dict):
                continue
            for uid in entry.get("part_uids") or []:
                known.add(str(uid))
            primary = entry.get("primary_part_uid")
            if primary:
                    known.add(str(primary))

    disassembly = vehicle_dir / "disassembly_sequences.json"
    if disassembly.exists():
        data = json.loads(disassembly.read_text(encoding="utf-8"))
        for seq in (data.get("sequences") or {}).values():
            if not isinstance(seq, dict):
                continue
            for step in seq.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                for uid in step.get("part_uids") or []:
                    known.add(str(uid))
    return known


def _is_valid_axis(axis: object) -> bool:
    if not isinstance(axis, list) or len(axis) != 3:
        return False
    for v in axis:
        if not isinstance(v, (int, float)):
            return False
        if not math.isfinite(float(v)):
            return False
    return True


def main() -> None:
    errors: list[str] = []
    checked = 0
    for vehicle in sorted(VEHICLES.iterdir()):
        if not vehicle.is_dir():
            continue
        catalog = vehicle / "part_motion_catalog.json"
        if not catalog.exists():
            continue
        checked += 1
        doc = json.loads(catalog.read_text(encoding="utf-8"))
        motions = doc.get("motions") or {}
        known = _known_uids(vehicle)
        for uid, rec in motions.items():
            if not isinstance(rec, dict):
                errors.append(f"{vehicle.name}:{uid} invalid record object")
                continue
            axis = rec.get("removal_axis")
            dist = rec.get("explosion_distance")
            if not _is_valid_axis(axis):
                errors.append(f"{vehicle.name}:{uid} malformed removal_axis")
            if not isinstance(dist, (int, float)) or not math.isfinite(float(dist)):
                errors.append(f"{vehicle.name}:{uid} malformed explosion_distance")
            if known and uid not in known:
                errors.append(f"{vehicle.name}:{uid} not found in dtc_mesh_map universe")

    if errors:
        print("Validation errors:")
        for e in errors:
            print(f"- {e}")
        raise SystemExit(1)
    print(f"part_motion_catalog validation passed for {checked} vehicle(s)")


if __name__ == "__main__":
    main()
