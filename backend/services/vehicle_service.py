"""VIN-driven vehicle resolution against the asset manifest.

Given a VIN read from the OBD adapter, this module:

1. Decodes the model year from VIN position 10 (ISO 3779 / SAE J272 / FMVSS
   Part 565).
2. Walks ``client/public/assets/vehicles/manifest.json`` looking for a
   matching ``vin_patterns`` regex, sorted by ``vin_pattern_priority``.
3. Loads the matching ``vehicle_profile.yaml`` so callers receive the
   sensor threshold table along with the asset paths.
4. Falls back to ``manifest.default_asset`` (typically ``generic_sedan``)
   when no specific profile matches.

Year-range mismatches do NOT reject a VIN match — VIN patterns are the
primary key. A mismatch is logged at WARNING for the technician to
review, but the matched profile is still returned. This keeps the system
useful when a VIN year code drifts (test fixtures, gray-market imports,
year-boundary builds).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────── VIN year decoding

# ISO 3779 model-year codes for the 2010-2039 cycle. The same codes also
# encode 1980-2009 — disambiguation requires position 7 (alpha = ≥2010 for
# passenger vehicles since 2010), but for AutoDiag the modern cycle is the
# only one we care about. Letters I, O, Q, U, Z are never used. Digit 0
# is also never used — VIN year codes go 1-9 then wrap to A.
_YEAR_LETTERS = "ABCDEFGHJKLMNPRSTVWXY"  # 21 chars
_YEAR_DIGITS = "123456789"  # 9 chars
_FORBIDDEN_YEAR_CHARS = frozenset("IOQUZ0")

VIN_YEAR_TABLE: dict[str, int] = {
    **{ch: 2010 + i for i, ch in enumerate(_YEAR_LETTERS)},
    **{ch: 2031 + i for i, ch in enumerate(_YEAR_DIGITS)},
}


def decode_vin_year(char: str) -> int:
    """Decode VIN position 10 (the model-year code) into a calendar year.

    Args:
        char: Single character from VIN position 10. Case insensitive.

    Returns:
        The calendar year in the 2010-2039 cycle.

    Raises:
        ValueError: if the character is one of ``I``, ``O``, ``Q``, ``U``,
            ``Z``, or ``0`` (none of which are valid VIN year codes), or
            if it is otherwise not a recognised year code.
    """
    if not char or len(char) != 1:
        raise ValueError(f"VIN year code must be exactly one character, got {char!r}")
    ch = char.upper()
    if ch in _FORBIDDEN_YEAR_CHARS:
        raise ValueError(f"{ch!r} is not a valid VIN year code (reserved/skipped)")
    try:
        return VIN_YEAR_TABLE[ch]
    except KeyError as exc:
        raise ValueError(f"{ch!r} is not a recognised VIN year code") from exc


# ───────────────────────────────────────────────────────── data class


@dataclass(frozen=True)
class VehicleProfile:
    """Resolved vehicle metadata + asset paths for a single VIN.

    Attribute names match the user-facing manifest fields where possible.
    ``sensor_thresholds`` is loaded eagerly from the YAML profile so the
    sensor agent can run threshold checks without a second I/O hop.
    """

    id: str
    make: str
    model: str
    year_range: tuple[int, int]
    glb_path: str
    profile_path: str
    dtc_map_path: str
    disassembly_path: str
    sensor_thresholds: dict[str, dict[str, Any]] = field(default_factory=dict)
    vin: Optional[str] = None
    decoded_year: Optional[int] = None

    def to_client_payload(self) -> dict[str, Any]:
        """Project the profile to the JSON shape the frontend consumes.

        Excludes the heavy ``sensor_thresholds`` dict — that stays
        backend-side and is reached through dedicated tool calls.
        """
        return {
            "vehicle_id": self.id,
            "make": self.make,
            "model": self.model,
            "year_range": list(self.year_range),
            "decoded_year": self.decoded_year,
            "vin": self.vin,
            "glb_path": self.glb_path,
            "dtc_map_path": self.dtc_map_path,
            "disassembly_path": self.disassembly_path,
        }


# ────────────────────────────────────────────────── path / manifest helpers


def _project_root() -> Path:
    """Walk upward from this file until we find the repo root.

    The root is identified by the presence of ``client/public/assets``
    (which is where ``manifest.json`` lives). Falling back to two levels
    up handles the typical ``backend/services/`` layout.
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "client" / "public" / "assets" / "vehicles").exists():
            return parent
    return here.parents[2]


def default_manifest_path(project_root: Optional[Path] = None) -> Path:
    """Absolute path to the canonical ``manifest.json`` for this checkout."""
    root = project_root or _project_root()
    return root / "client" / "public" / "assets" / "vehicles" / "manifest.json"


def load_manifest(manifest_path: Optional[Path] = None) -> dict[str, Any]:
    """Read and parse the asset manifest.

    Args:
        manifest_path: Override path for the manifest JSON. Defaults to
            ``client/public/assets/vehicles/manifest.json`` under the
            detected project root.

    Returns:
        The raw decoded JSON dict — not validated, callers should treat
        it as data only.
    """
    path = manifest_path or default_manifest_path()
    return json.loads(path.read_text(encoding="utf-8"))


# ─────────────────────────────────────────────────────────────── resolver


def resolve_vehicle_model(
    vin: str,
    *,
    manifest: Optional[dict[str, Any]] = None,
    project_root: Optional[Path] = None,
) -> VehicleProfile:
    """Resolve a VIN to a fully-loaded :class:`VehicleProfile`.

    The match algorithm is:

    1. Sort manifest entries by ``vin_pattern_priority`` descending
       (default 0 when absent).
    2. Walk entries in order; the first whose ``vin_patterns`` regexes
       match the VIN wins.
    3. If nothing matches, fall back to the entry whose ``asset_id``
       equals ``manifest.default_asset`` (else the lowest-priority entry).

    Year-range mismatches are logged but not enforced.

    Args:
        vin: The 17-character VIN string. Shorter strings are still
            accepted — year decoding is skipped if position 10 is missing.
        manifest: Pre-loaded manifest dict (test injection hook). When
            ``None``, the canonical manifest is loaded from disk.
        project_root: Override for path resolution (test injection).

    Returns:
        A :class:`VehicleProfile` populated with the resolved asset paths
        and (when the YAML exists on disk) the sensor threshold table.
    """
    root = project_root or _project_root()
    if manifest is None:
        manifest = load_manifest(default_manifest_path(root))

    decoded_year: Optional[int] = None
    if len(vin) >= 10:
        try:
            decoded_year = decode_vin_year(vin[9])
        except ValueError:
            log.debug("VIN %s has unparseable year code %r", vin, vin[9])

    entries = sorted(
        manifest.get("vehicles", []),
        key=lambda v: v.get("vin_pattern_priority", 0),
        reverse=True,
    )
    if not entries:
        raise ValueError("vehicle manifest has no entries")

    matched: Optional[dict[str, Any]] = None
    for entry in entries:
        for pattern in entry.get("vin_patterns", []):
            if re.match(pattern, vin):
                matched = entry
                break
        if matched is not None:
            break

    if matched is None:
        default_id = manifest.get("default_asset")
        if default_id:
            matched = next(
                (e for e in entries if e.get("asset_id") == default_id),
                entries[-1],
            )
        else:
            matched = entries[-1]
        log.info("VIN %s did not match any pattern; falling back to %s",
                 vin, matched.get("asset_id"))

    if decoded_year is not None:
        lo, hi = matched["year_range"]
        if not (lo <= decoded_year <= hi):
            log.warning(
                "VIN %s decoded year %d outside %s range %s — using anyway",
                vin, decoded_year, matched.get("asset_id"), matched["year_range"],
            )

    sensor_thresholds = _load_thresholds(matched["paths"]["vehicle_profile"], root)

    return VehicleProfile(
        id=matched["asset_id"],
        make=matched["make"],
        model=matched["model"],
        year_range=tuple(matched["year_range"]),
        glb_path=matched["paths"]["glb"],
        profile_path=matched["paths"]["vehicle_profile"],
        dtc_map_path=matched["paths"]["dtc_mesh_map"],
        disassembly_path=matched["paths"]["disassembly_sequences"],
        sensor_thresholds=sensor_thresholds,
        vin=vin,
        decoded_year=decoded_year,
    )


def _load_thresholds(profile_path_str: str, project_root: Path) -> dict[str, dict[str, Any]]:
    """Best-effort load of ``sensor_thresholds`` from a vehicle profile YAML.

    Returns an empty dict (with a warning) if the file is missing or the
    YAML cannot be parsed. The resolver should never crash because a
    profile YAML hasn't been written yet.
    """
    candidate = (project_root / profile_path_str).resolve()
    if not candidate.exists():
        log.debug("vehicle profile YAML not found at %s", candidate)
        return {}
    try:
        data = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        log.warning("could not parse vehicle profile %s: %s", candidate, exc)
        return {}
    return data.get("sensor_thresholds", {}) or {}
