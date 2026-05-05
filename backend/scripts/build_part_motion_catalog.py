"""Build per-vehicle part_motion_catalog.json from disassembly sequences.

Usage:
    python backend/scripts/build_part_motion_catalog.py
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
VEHICLES = REPO / "client" / "public" / "assets" / "vehicles"


def _norm_axis(raw: Any) -> list[float]:
    if not isinstance(raw, list) or len(raw) != 3:
        return [0.0, 1.0, 0.0]
    out: list[float] = []
    for v in raw[:3]:
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            out.append(0.0)
    if out == [0.0, 0.0, 0.0]:
        return [0.0, 1.0, 0.0]
    return out


def _build_for_vehicle(vehicle_dir: Path) -> int:
    src = vehicle_dir / "disassembly_sequences.json"
    if not src.exists():
        return 0
    doc = json.loads(src.read_text(encoding="utf-8"))
    motions: dict[str, dict[str, Any]] = {}

    for seq in (doc.get("sequences") or {}).values():
        if not isinstance(seq, dict):
            continue
        for step in seq.get("steps") or []:
            if not isinstance(step, dict):
                continue
            axis = _norm_axis(step.get("removal_axis"))
            distance = float(step.get("explosion_distance") or 0.25)
            for uid in step.get("part_uids") or []:
                uid = str(uid).strip()
                if not uid:
                    continue
                if uid not in motions:
                    motions[uid] = {
                        "removal_axis": axis,
                        "explosion_distance": distance,
                        "prerequisites": [],
                    }

    out = {
        "schema_version": 1,
        "asset_id": vehicle_dir.name,
        "motions": motions,
    }
    dst = vehicle_dir / "part_motion_catalog.json"
    dst.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    return len(motions)


def main() -> None:
    count = 0
    for child in sorted(VEHICLES.iterdir()):
        if not child.is_dir():
            continue
        built = _build_for_vehicle(child)
        if built:
            print(f"{child.name}: wrote {built} motion records")
            count += 1
    if count == 0:
        raise SystemExit("No vehicle disassembly sequences found.")


if __name__ == "__main__":
    main()

