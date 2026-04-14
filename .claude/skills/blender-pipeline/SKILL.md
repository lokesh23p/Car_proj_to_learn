---
name: blender-pipeline
description: >
  Blender authoring and export patterns for AutoDiag 3D vehicle assets. Load
  this skill when adding a new vehicle, tagging parts with custom properties,
  exporting GLBs, validating the part hierarchy, or running gltf-transform
  optimizations. Covers the 7-level hierarchy, the part_uid schema, required
  custom properties, the validation script, and the optimization pipeline.
---

# blender-pipeline — 3D Asset Authoring

## When to use this skill

- Adding or updating a vehicle under `client/public/assets/vehicles/`
- Tagging meshes with `part_uid` and related custom properties in Blender
- Writing or running `assign_metadata.py` / `validate_model.py`
- Producing `dtc_mesh_map.json` and `disassembly_sequences.json`
- Running `gltf-transform` to optimize a GLB

> Blender is **GPL-2.0**. It is an authoring tool only — it never ships with
> the application. The GLBs it exports are data files, not derivative works
> of Blender, and remain under the project's permissive license.

## The 7-level hierarchy

```
1. Vehicle              the whole vehicle               1
2. Domain               PWR / CHS / BDY / ELE / HVAC    5–7
3. System               ENG / TRANS / BRAKE / STEER     15–25
4. Subsystem            IGN / FUEL / COOL               40–70
5. Assembly             CYLHEAD / CALIPER / WIRELOOM   100–200
6. Component            SPARKPLUG / DISC / SENSOR      300–800
7. Fastener             BOLT / NUT / CLIP              LOD-gated
```

Triangle budget: 100K–200K total. Fasteners are LOD-gated — invisible at
the default zoom and only swap in when the camera flies close to an
assembly.

## part_uid schema

```
{DOMAIN}.{SYSTEM}.{SUBSYSTEM}.{ASSEMBLY}.{COMPONENT}.{INSTANCE}
```

Rules:

- All segments are uppercase ASCII, 2–10 chars, `[A-Z0-9]+`.
- Six segments, always. Use `NA` for placeholder if a level doesn't apply
  (rare — usually you can find a real grouping).
- Instance suffix lets you address `CYL1` vs `CYL2` independently.
- Prefix queries are first-class: `PWR.ENG.*` = all engine parts.

Examples:

```
PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1
PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL2
PWR.ENG.FUEL.RAIL.INJECTOR.CYL1
CHS.BRAKE.HYDR.CALIPER.PISTON.FL
ELE.PWR.BAT.PACK.CELL.MOD03_C12
HVAC.AC.REFR.COMP.CLUTCH.MAIN
```

## Required custom properties (per mesh)

Set on each mesh in Blender via Object Properties → Custom Properties.
`Export Custom Properties` must be **enabled** in the glTF exporter.

| Key                | Type   | Required | Notes                                       |
|--------------------|--------|----------|---------------------------------------------|
| `part_uid`         | string | ✓        | Must match the regex above                  |
| `display_name`     | string | ✓        | Human label                                 |
| `domain`           | string | ✓        | Matches segment 1 of part_uid               |
| `system`           | string | ✓        | Matches segment 2                           |
| `subsystem`        | string | ✓        | Matches segment 3                           |
| `related_dtcs`     | string | ✓        | JSON-stringified `string[]`, e.g. `["P0301"]` |
| `part_number`      | string |          | OEM part number                             |
| `related_pids`     | string |          | JSON-stringified `string[]`                 |
| `connected_parts`  | string |          | JSON-stringified `part_uid[]`               |
| `disassembly_group`| string |          | Used by exploded view                       |
| `torque_spec`      | float  |          | Newton-meters                               |
| `material_zone`    | string |          | For X-ray grouping                          |

> Blender stores custom properties as native Python types. Lists must be
> serialized to JSON strings because glTF extras only round-trip primitives.

## assign_metadata.py — bulk tagging helper

```python
# .claude/skills/blender-pipeline/scripts/assign_metadata.py
"""Tag selected meshes with AutoDiag custom properties.

Run inside Blender:
    1. Select the meshes you want to tag.
    2. Open the Scripting workspace.
    3. Edit the PARTS dict below and run the script.
"""
import bpy
import json
import re

PART_UID_RE = re.compile(r"^[A-Z0-9]+(\.[A-Z0-9]+){5}$")

PARTS = {
    # blender object name → metadata
    "SparkPlug.001": {
        "part_uid": "PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1",
        "display_name": "Spark plug, cylinder 1",
        "domain": "PWR", "system": "ENG", "subsystem": "IGN",
        "related_dtcs": ["P0301", "P0351"],
        "part_number": "DENSO IK20TT",
        "torque_spec": 25.0,
        "disassembly_group": "ignition_top",
    },
}

for obj_name, meta in PARTS.items():
    obj = bpy.data.objects.get(obj_name)
    if obj is None:
        print(f"[skip] no object named {obj_name}")
        continue
    if not PART_UID_RE.match(meta["part_uid"]):
        raise ValueError(f"bad part_uid: {meta['part_uid']}")
    for k, v in meta.items():
        if isinstance(v, (list, dict)):
            obj[k] = json.dumps(v)
        else:
            obj[k] = v
    print(f"[ok] tagged {obj_name} → {meta['part_uid']}")
```

## validate_model.py — pre-export validation

Run **before** every export. Fails loudly on any structural issue.

```python
# .claude/skills/blender-pipeline/scripts/validate_model.py
"""Validate the active Blender scene against AutoDiag conventions."""
import bpy, re, json, sys

PART_UID_RE = re.compile(r"^[A-Z0-9]+(\.[A-Z0-9]+){5}$")
REQUIRED = ("part_uid", "display_name", "domain", "system", "subsystem", "related_dtcs")

errors: list[str] = []
seen: dict[str, str] = {}
total_tris = 0

for obj in bpy.data.objects:
    if obj.type != "MESH":
        continue
    me = obj.data
    total_tris += sum(len(p.vertices) - 2 for p in me.polygons)

    if "part_uid" not in obj.keys():
        # untagged decoration is allowed but warned
        continue

    for k in REQUIRED:
        if k not in obj.keys():
            errors.append(f"{obj.name}: missing required custom property '{k}'")

    uid = obj["part_uid"]
    if not PART_UID_RE.match(uid):
        errors.append(f"{obj.name}: bad part_uid '{uid}'")
    if uid in seen:
        errors.append(f"{obj.name}: duplicate part_uid '{uid}' (also on {seen[uid]})")
    seen[uid] = obj.name

    try:
        json.loads(obj.get("related_dtcs", "[]"))
    except json.JSONDecodeError as e:
        errors.append(f"{obj.name}: related_dtcs is not valid JSON ({e})")

    domain_seg = uid.split(".")[0]
    if obj.get("domain") != domain_seg:
        errors.append(f"{obj.name}: domain '{obj.get('domain')}' ≠ part_uid segment '{domain_seg}'")

print(f"Tagged parts: {len(seen)}")
print(f"Total triangles: {total_tris}")
if not (100_000 <= total_tris <= 200_000):
    print(f"WARN: triangle count {total_tris} outside 100K–200K budget")

if errors:
    print(f"\n{len(errors)} ERRORS:")
    for e in errors:
        print(f"  {e}")
    sys.exit(1)

print("OK — model is valid.")
```

## Export settings

File → Export → glTF 2.0 (.glb), with:

| Setting                           | Value                       |
|-----------------------------------|-----------------------------|
| Format                            | glTF Binary (.glb)          |
| Include → Selected Objects        | Off (export all)            |
| Include → Custom Properties       | **ON** (required)           |
| Transform → +Y Up                 | On                          |
| Geometry → Apply Modifiers        | On                          |
| Geometry → UVs / Normals / Tangents | On                        |
| Geometry → Vertex Colors          | Off (unless used)           |
| Compression                       | Off here — handled by gltf-transform |
| Animation                         | Off (Phase 1)               |
| Lighting                          | Khronos PBR                 |

Save the result to `client/public/assets/vehicles/<vehicle_id>/vehicle.glb`.

## gltf-transform optimization

After export, run optimization to ship a smaller, GPU-friendly file:

```bash
# install once (Apache 2.0 / MIT)
npm install -g @gltf-transform/cli

# inspect first
gltf-transform inspect vehicle.glb

# the canonical AutoDiag pipeline
gltf-transform optimize vehicle.glb vehicle_opt.glb \
    --compress meshopt \
    --texture-compress webp \
    --simplify true \
    --simplify-error 0.0001 \
    --weld true

# verify nothing broke
gltf-transform inspect vehicle_opt.glb
gltf-transform validate vehicle_opt.glb
```

> Use **MeshOpt**, not Draco. MeshOpt decodes faster, plays better with the
> GPU vertex cache, and — critically — preserves glTF `extras`, which is
> where every `part_uid` lives. Draco strips them.

After optimization, rename `vehicle_opt.glb` → `vehicle.glb` and verify in
the client by loading and checking that `buildPartRegistry` returns the
expected count.

## Directory layout per vehicle

```
client/public/assets/vehicles/toyota_corolla_2020/
├─ vehicle.glb                  # optimized GLB
├─ vehicle_profile.yaml         # PIDs, thresholds, sensor mappings
├─ dtc_mesh_map.json            # DTC code → part_uid[] (denormalized for fast UI)
└─ disassembly_sequences.json   # ordered disassembly_group steps per task
```

`manifest.json` (one level up) maps a VIN pattern (WMI prefix or full
17-char) to the directory name above.

## Don't

- Don't ship Blender or any Blender-derived script with the app.
- Don't disable "Export Custom Properties" — the registry depends on it.
- Don't use Draco compression — it strips glTF extras.
- Don't reuse a `part_uid` across two meshes — the registry is keyed on it.
- Don't exceed 200K triangles — the digital twin must run on integrated GPUs.
- Don't store DTC codes in mesh names — they belong in `related_dtcs`.
- Don't bake animations into the GLB in Phase 1 — exploded-view motion is
  driven from React with @react-spring/three.

## References

- Client-side counterpart: `.claude/skills/r3f-twin/SKILL.md`
- assign_metadata.py: `scripts/assign_metadata.py`
- validate_model.py: `scripts/validate_model.py`
- CLAUDE.md §4 — Blender pipeline overview
