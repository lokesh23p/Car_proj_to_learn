#!/usr/bin/env python3
"""Build client disassembly_sequences.json for generic_dev_vehicle from DTC primaries.

Run from repo root:
  python backend/scripts/build_generic_dev_disassembly_sequences.py
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "client/public/assets/vehicles/generic_dev_vehicle/disassembly_sequences.json"
DTC_MAP = REPO / "client/public/assets/vehicles/generic_dev_vehicle/dtc_mesh_map.json"
PARTS_JSON = REPO / "blender_custom_properties.json"

AXIS_Y = [0, 1, 0]
AXIS_Z = [0, 0, 1]


def _step(
    index: int,
    instruction: str,
    part_uids: list[str],
    explosion_distance: float,
    removal_axis: list[float] | None = None,
    tools: list[str] | None = None,
    torque_nm: float | None = None,
    warning: str | None = None,
) -> dict[str, Any]:
    s: dict[str, Any] = {
        "index": index,
        "instruction": instruction,
        "part_uids": part_uids,
        "removal_axis": removal_axis or AXIS_Y,
        "explosion_distance": explosion_distance,
    }
    if tools:
        s["tools"] = tools
    if torque_nm is not None:
        s["torque_nm"] = torque_nm
    if warning:
        s["warning"] = warning
    return s


def _spark_plug_sequence(cyl: int) -> dict[str, Any]:
    plug = f"PWR.ENG.IGN.SPARKPLUG.CYL{cyl}"
    return {
        "title": f"Replace Spark Plug — Cylinder {cyl}",
        "estimated_minutes": 20,
        "required_tools": [
            "10mm socket",
            "16mm spark plug socket",
            "torque wrench",
            "ratchet",
        ],
        "steps": [
            _step(
                1,
                "Open the bonnet and secure the prop rod.",
                ["BDY.EXT.PNL.BONNET"],
                0.4,
            ),
            _step(
                2,
                "Remove the valve cover fasteners, then lift the cylinder head cover straight up.",
                ["PWR.ENG.CYLHD.COVER"],
                0.5,
                tools=["10mm socket", "ratchet"],
                warning="Work on a cold engine to avoid burns.",
            ),
            _step(
                3,
                f"Remove cylinder {cyl} spark plug with a 16mm spark plug socket; inspect the electrode.",
                [plug],
                0.3,
                tools=["16mm spark plug socket", "ratchet"],
            ),
            _step(
                4,
                "Hand-thread the new plug, then torque to 25 Nm.",
                [plug],
                -0.3,
                tools=["16mm spark plug socket", "torque wrench"],
                torque_nm=25,
            ),
        ],
    }


def _tier0_sequences() -> dict[str, dict[str, Any]]:
    return {
        "spark_plug_cyl1": _spark_plug_sequence(1),
        "spark_plug_cyl2": _spark_plug_sequence(2),
        "spark_plug_cyl3": _spark_plug_sequence(3),
        "spark_plug_cyl4": _spark_plug_sequence(4),
        "air_filter_replacement": {
            "title": "Replace Air Filter Element",
            "estimated_minutes": 15,
            "required_tools": ["Phillips screwdriver"],
            "steps": [
                _step(
                    1,
                    "Open the bonnet and secure the prop rod.",
                    ["BDY.EXT.PNL.BONNET"],
                    0.4,
                ),
                _step(
                    2,
                    "Loosen the duct clamp and slide the intake duct toward the air cleaner.",
                    ["PWR.FUEL.INTK.THRT_TO_CLEANER"],
                    0.35,
                    tools=["Phillips screwdriver"],
                    removal_axis=AXIS_Z,
                ),
                _step(
                    3,
                    "Open the air cleaner housing to expose the filter element.",
                    ["PWR.FUEL.INTK.AIRCLEANER"],
                    0.3,
                    tools=["Phillips screwdriver"],
                ),
                _step(
                    4,
                    "Remove the air filter element for inspection or replacement.",
                    ["PWR.FUEL.INTK.AIRFILTER"],
                    0.25,
                ),
            ],
        },
    }


def _part_meta() -> dict[str, dict[str, Any]]:
    data = json.loads(PARTS_JSON.read_text(encoding="utf-8"))
    return {p["part_uid"]: p for p in data.get("parts", []) if p.get("part_uid")}


def _collect_dtc_primaries() -> set[str]:
    dtc = json.loads(DTC_MAP.read_text(encoding="utf-8"))
    out: set[str] = set()
    for entry in dtc.get("dtcs", {}).values():
        p = entry.get("primary_part_uid")
        if isinstance(p, str) and p.strip():
            out.add(p.strip())
    return out


def _uids_covered(sequences: dict[str, dict[str, Any]]) -> set[str]:
    found: set[str] = set()
    for seq in sequences.values():
        for step in seq.get("steps", []) or []:
            for u in step.get("part_uids") or []:
                found.add(u)
    return found


def _svc_key(part_uid: str) -> str:
    return "svc_" + part_uid.lower().replace(".", "_")


def _stub_sequence(part_uid: str, meta: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Minimal access path + target motion for RepairPlanner coverage."""
    p = meta.get(part_uid, {})
    disp = str(p.get("display_name") or part_uid)
    tools = [t for t in (p.get("disassembly_tools") or []) if isinstance(t, str)]
    steps: list[dict[str, Any]] = []
    n = 0

    def push(
        text: str,
        uids: list[str],
        dist: float,
        axis: list[float] | None = None,
        tools: list[str] | None = None,
        torque_nm: float | None = None,
        warning: str | None = None,
    ) -> None:
        nonlocal n
        n += 1
        steps.append(
            _step(
                n,
                text,
                uids,
                dist,
                removal_axis=axis,
                tools=tools,
                torque_nm=torque_nm,
                warning=warning,
            )
        )

    # Front disc brake — wheel off first
    if part_uid in ("CHS.BRK.DISC.ROTOR.FL", "CHS.BRK.DISC.CALIPER.FL"):
        push(
            "Safely lift the vehicle and remove the front left wheel.",
            ["BDY.EXT.WHL.FL"],
            0.45,
        )
    elif part_uid in ("CHS.BRK.DISC.ROTOR.FR", "CHS.BRK.DISC.CALIPER.FR"):
        push(
            "Safely lift the vehicle and remove the front right wheel.",
            ["BDY.EXT.WHL.FR"],
            0.45,
        )
    elif part_uid == "CHS.BRK.DRUM.BRAKE.RL":
        push(
            "Safely lift the vehicle and remove the rear left wheel.",
            ["BDY.EXT.WHL.RL"],
            0.45,
        )
    elif part_uid == "CHS.BRK.DRUM.BRAKE.RR":
        push(
            "Safely lift the vehicle and remove the rear right wheel.",
            ["BDY.EXT.WHL.RR"],
            0.45,
        )
    # Underbody exhaust / oil pan / fuel tank / pump / filler
    elif part_uid.startswith("PWR.EXH") or part_uid in (
        "PWR.ENG.LUB.OILPAN",
        "PWR.FUEL.DEL.TANK",
        "PWR.FUEL.DEL.PUMP",
        "PWR.FUEL.DEL.FILLER_NECK",
    ):
        push(
            "Raise the vehicle safely and remove the skid plate for underbody access.",
            ["BDY.EXT.UNDR.SKIDPLATE"],
            0.35,
        )
    # Typical under-hood powertrain / cooling / intake (not underbody)
    elif part_uid.startswith("PWR."):
        push(
            "Open the bonnet and secure the prop rod.",
            ["BDY.EXT.PNL.BONNET"],
            0.4,
        )

    # Cylinder head — expose valvetrain without listing spark plugs (spark sequences stay exact-match).
    if part_uid == "PWR.ENG.CYLHD.HEAD":
        push(
            "Remove the valve cover fasteners, then lift the cylinder head cover.",
            ["PWR.ENG.CYLHD.COVER"],
            0.5,
            tools=["10mm socket", "ratchet"],
            warning="Work on a cold engine.",
        )

    # Intake manifold — add duct motion consistent with air path
    if part_uid == "PWR.FUEL.INTK.MANIFOLD":
        push(
            "Loosen the duct clamp and move the throttle-to-cleaner duct aside.",
            ["PWR.FUEL.INTK.THRT_TO_CLEANER"],
            0.3,
            axis=AXIS_Z,
            tools=["Phillips screwdriver"],
        )

    push(
        f"Access and service the {disp} per OEM procedure.",
        [part_uid],
        0.4,
        tools=tools or None,
    )

    return {
        "title": f"Service — {disp}",
        "estimated_minutes": max(15, 5 * len(steps)),
        "required_tools": tools,
        "steps": steps,
    }


def build_document() -> dict[str, Any]:
    meta = _part_meta()
    primaries = _collect_dtc_primaries()
    sequences = _tier0_sequences()
    covered = _uids_covered(sequences)

    for uid in sorted(primaries):
        if uid not in meta:
            raise ValueError(f"DTC primary_part_uid not in blender_custom_properties: {uid}")
        if uid in covered:
            continue
        key = _svc_key(uid)
        sequences[key] = _stub_sequence(uid, meta)
        covered.update(_uids_covered({key: sequences[key]}))

    missing = primaries - covered
    if missing:
        raise ValueError(f"Primaries still not covered by any step: {sorted(missing)}")

    return {
        "schema_version": 2,
        "asset_id": "generic_dev_vehicle",
        "sequences": sequences,
    }


def main() -> None:
    doc = build_document()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {OUT} ({len(doc['sequences'])} sequences)")


if __name__ == "__main__":
    main()
