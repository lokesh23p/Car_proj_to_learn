"""Bulk-assign AutoDiag custom properties to Blender objects.

Usage in Blender:
1. Open this file in Blender's Scripting workspace.
2. Optionally edit METADATA_JSON_PATH if your JSON is elsewhere.
3. Run the script.

Expected JSON format:
- Top-level key: "parts" (list)
- Each part contains "blender_object_name" and custom properties to assign.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import bpy


# Leave as None to auto-discover near blend/script/cwd.
METADATA_JSON_PATH: str | None = None
DEFAULT_METADATA_FILENAME = "blender_custom_properties.json"


def _candidate_paths() -> list[Path]:
    candidates: list[Path] = []

    if METADATA_JSON_PATH:
        candidates.append(Path(METADATA_JSON_PATH).expanduser())
        return candidates

    # 1) Next to the current .blend file.
    if bpy.data.filepath:
        blend_dir = Path(bpy.data.filepath).resolve().parent
        candidates.append(blend_dir / DEFAULT_METADATA_FILENAME)

    # 2) Next to this script (works when saved as a file).
    try:
        script_dir = Path(__file__).resolve().parent
        candidates.append(script_dir.parent / DEFAULT_METADATA_FILENAME)
        candidates.append(script_dir / DEFAULT_METADATA_FILENAME)
    except NameError:
        # __file__ may be unavailable when run from Blender's text block.
        pass

    # 3) Current working directory fallback.
    candidates.append(Path.cwd() / DEFAULT_METADATA_FILENAME)

    # De-duplicate while preserving order.
    deduped: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path)
        if key not in seen:
            seen.add(key)
            deduped.append(path)
    return deduped


def _resolve_metadata_path() -> Path:
    for path in _candidate_paths():
        if path.exists():
            return path
    checked = "\n".join(f"  - {p}" for p in _candidate_paths())
    raise FileNotFoundError(
        "Could not locate metadata JSON. Checked:\n"
        f"{checked}\n\n"
        "Set METADATA_JSON_PATH explicitly in this script."
    )


def _serialize_value(value: Any) -> Any:
    if isinstance(value, (list, dict)):
        return json.dumps(value)
    return value


def assign_metadata() -> None:
    metadata_path = _resolve_metadata_path()
    with metadata_path.open("r", encoding="utf-8") as f:
        payload = json.load(f)

    parts = payload.get("parts", [])
    if not isinstance(parts, list):
        raise ValueError("Invalid metadata JSON: 'parts' must be a list.")

    total = len(parts)
    assigned = 0
    missing: list[str] = []
    bad_rows: list[str] = []

    for part in parts:
        if not isinstance(part, dict):
            bad_rows.append("<non-dict row>")
            continue

        obj_name = part.get("blender_object_name")
        if not obj_name:
            bad_rows.append("<missing blender_object_name>")
            continue

        obj = bpy.data.objects.get(obj_name)
        if obj is None:
            missing.append(obj_name)
            continue

        for key, value in part.items():
            if key == "blender_object_name":
                continue
            obj[key] = _serialize_value(value)

        assigned += 1
        print(f"[ok] {obj_name} -> {part.get('part_uid', '<no part_uid>')}")

    print("\n=== Assignment Summary ===")
    print(f"Metadata file: {metadata_path}")
    print(f"Rows in JSON: {total}")
    print(f"Assigned: {assigned}")
    print(f"Missing objects: {len(missing)}")
    print(f"Invalid rows: {len(bad_rows)}")

    if missing:
        print("\n[missing object names]")
        for name in missing:
            print(f"  - {name}")

    if bad_rows:
        print("\n[invalid metadata rows]")
        for row in bad_rows:
            print(f"  - {row}")


if __name__ == "__main__":
    assign_metadata()
