"""Generate a placeholder vehicle GLB for the R3F twin until real Blender assets land.

Creates five colored boxes representing engine/chassis parts, each tagged with
glTF node extras matching our custom-properties schema (part_uid, display_name,
domain, system, subsystem, related_dtcs). The R3F loader copies node.extras into
``Object3D.userData`` automatically, so ``buildPartRegistry`` sees the same
fields it would from a real Blender export.

Usage:
    python backend/scripts/generate_test_glb.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pygltflib
import trimesh


# ─── part definitions ─────────────────────────────────────────────────
# (part_uid, display_name, domain, system, subsystem, related_dtcs,
#  position [x,y,z], size [w,h,d], hex_color, material_zone)
#
# material_zone values (used by the X-ray controller):
#   "xray_body"        — body panels, become translucent in X-ray mode
#   "highlight_target" — internals that stay opaque + receive highlights
#   "opaque_internal"  — internals that stay visible but slightly translucent
PARTS: list[
    tuple[str, str, str, str, str, list[str], list[float], list[float], str, str]
] = [
    (
        "PWR.ENG.IGN.SPARKPLUG.CYL1",
        "Spark Plug — Cylinder 1",
        "PWR", "ENG", "IGN",
        ["P0301", "P0300"],
        [-0.6, 0.6, 0.0], [0.18, 0.35, 0.18],
        "#ef4444",
        "highlight_target",
    ),
    (
        "PWR.ENG.IGN.COILPACK.CYL1",
        "Ignition Coil — Cylinder 1",
        "PWR", "ENG", "IGN",
        ["P0351", "P0301"],
        [-0.6, 1.05, 0.0], [0.22, 0.25, 0.22],
        "#f59e0b",
        "highlight_target",
    ),
    (
        "PWR.ENG.IGN.HARNESS.CYL1",
        "Ignition Coil Harness Connector — Cylinder 1",
        "PWR", "ENG", "IGN",
        [],
        [-0.6, 1.27, 0.0], [0.16, 0.06, 0.16],
        "#facc15",
        "highlight_target",
    ),
    (
        "PWR.ENG.COVER.MAIN.TOP",
        "Plastic Engine Cover",
        "PWR", "ENG", "COVER",
        [],
        [0.0, 1.40, 0.0], [2.6, 0.08, 2.2],
        "#94a3b8",
        "opaque_internal",
    ),
    (
        "PWR.ENG.FUEL.MAF_SENSOR",
        "Mass Air Flow Sensor",
        "PWR", "ENG", "FUEL",
        ["P0101", "P0102", "P0171"],
        [0.4, 0.7, 0.6], [0.30, 0.20, 0.20],
        "#3b82f6",
        "opaque_internal",
    ),
    (
        "PWR.EXH.CAT.CONVERTER",
        "Catalytic Converter",
        "PWR", "EXH", "CAT",
        ["P0420", "P0430"],
        [0.0, 0.15, -0.9], [0.45, 0.25, 0.90],
        "#22c55e",
        "opaque_internal",
    ),
    (
        "CHS.BRK.ABS.SENSOR.FL",
        "ABS Wheel Speed Sensor — Front Left",
        "CHS", "BRK", "ABS",
        ["C0035"],
        [-1.1, 0.20, 1.1], [0.12, 0.12, 0.12],
        "#a855f7",
        "highlight_target",
    ),
    # ── Body shell parts — translucent in X-ray mode ─────────────────
    (
        "BDY.SHELL.PANEL.HOOD.MAIN.TOP",
        "Hood Panel",
        "BDY", "SHELL", "PANEL",
        [],
        [0.0, 1.55, 0.0], [3.2, 0.06, 4.4],
        "#64748b",
        "xray_body",
    ),
    (
        "BDY.SHELL.PANEL.SIDE.LEFT.MAIN",
        "Left Body Panel",
        "BDY", "SHELL", "PANEL",
        [],
        [-1.6, 0.7, 0.0], [0.06, 1.7, 4.4],
        "#64748b",
        "xray_body",
    ),
    (
        "BDY.SHELL.PANEL.SIDE.RIGHT.MAIN",
        "Right Body Panel",
        "BDY", "SHELL", "PANEL",
        [],
        [1.6, 0.7, 0.0], [0.06, 1.7, 4.4],
        "#64748b",
        "xray_body",
    ),
]


def _hex_to_rgba(hex_color: str) -> list[float]:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    return [r, g, b, 1.0]


def build_scene() -> trimesh.Scene:
    scene = trimesh.Scene()
    for part in PARTS:
        uid, _name, _domain, _sys, _sub, _dtcs, pos, size, color, _zone = part
        box = trimesh.creation.box(extents=size)
        box.visual.face_colors = [int(c * 255) for c in _hex_to_rgba(color)]
        transform = np.eye(4)
        transform[:3, 3] = pos
        # Use the part_uid as the node name so we can find it again after export.
        scene.add_geometry(box, node_name=uid, geom_name=uid, transform=transform)
    return scene


def write_extras(glb_path: Path) -> None:
    """Re-open the GLB and stamp glTF node extras for each part."""
    gltf = pygltflib.GLTF2().load(str(glb_path))

    extras_by_uid: dict[str, dict[str, object]] = {}
    for part in PARTS:
        uid, name, domain, sys_, sub, dtcs, _pos, _size, _col, zone = part
        extras_by_uid[uid] = {
            "part_uid": uid,
            "display_name": name,
            "domain": domain,
            "system": sys_,
            "subsystem": sub,
            # JSON-stringified — buildPartRegistry parses on read.
            "related_dtcs": json.dumps(dtcs),
            "material_zone": zone,
        }

    stamped = 0
    for node in gltf.nodes:
        if node.name and node.name in extras_by_uid:
            node.extras = extras_by_uid[node.name]
            stamped += 1

    if stamped != len(PARTS):
        raise RuntimeError(
            f"only stamped {stamped}/{len(PARTS)} nodes — "
            f"check trimesh node naming. Found nodes: {[n.name for n in gltf.nodes]}"
        )

    gltf.save(str(glb_path))


def main() -> None:
    out_path = (
        Path(__file__).resolve().parents[2]
        / "client" / "public" / "assets" / "vehicles"
        / "toyota_corolla_2020" / "vehicle.glb"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    scene = build_scene()
    scene.export(file_obj=str(out_path), file_type="glb")
    write_extras(out_path)

    print(f"wrote {out_path} ({out_path.stat().st_size} bytes, {len(PARTS)} parts)")


if __name__ == "__main__":
    main()
