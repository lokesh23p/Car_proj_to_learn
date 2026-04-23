"""Repair planner tool — loads disassembly sequences for a target part.

Reads ``client/public/assets/vehicles/<profile>/disassembly_sequences.json``
and returns the sequence whose steps touch the requested ``part_uid``.

Matching strategy (in order):

1. **Exact step match** — a sequence step lists the exact target ``part_uid``.
2. **Trailing-segment match** — the target's last two dot segments match any
   step's part_uid tail. This bridges the gap between the mesh-map uids
   (e.g. ``PWR.ENG.IGN.CYLHEAD.SPARKPLUG.CYL1``) and the slightly shorter
   form sometimes used in the disassembly JSON (``PWR.ENG.IGN.SPARKPLUG.CYL1``).
3. **Name hint** — the target's component token (``SPARKPLUG``, ``COIL``, ...)
   appears in the sequence key (``spark_plug_cyl1``, ``ignition_coil_cyl1``).

Returns ``{"ok": False, "reason": ...}`` when nothing matches so the agent
can fall back to an LLM-generated generic plan.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from backend.core.interfaces.tool_interface import ToolInterface

logger = logging.getLogger("autodiag.tools.repair_planner")


def _default_assets_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "client" / "public" / "assets" / "vehicles"
        if candidate.exists():
            return candidate
    return Path.cwd()


class RepairPlanner(ToolInterface):
    """Look up disassembly sequences by target part_uid."""

    name = "repair_planner"
    description = (
        "Look up a step-by-step disassembly sequence for a target part_uid "
        "in the active vehicle's disassembly_sequences.json. Returns the "
        "sequence title, estimated minutes, required tools, and ordered "
        "steps with part_uids, torque specs, and warnings. Returns ok=False "
        "when no sequence is defined for the target."
    )

    def __init__(
        self,
        assets_root: Path | None = None,
        preloaded: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        super().__init__()
        self._assets_root = assets_root or _default_assets_root()
        self._cache: dict[str, dict[str, Any]] = dict(preloaded or {})

    # ── public API ───────────────────────────────────────────────────

    def plan(self, part_uid: str, vehicle_profile_id: str) -> dict[str, Any]:
        """Return the best sequence for ``part_uid`` in this vehicle."""
        if not part_uid:
            return {"ok": False, "reason": "missing part_uid"}
        try:
            doc = self._load(vehicle_profile_id)
        except FileNotFoundError:
            return {"ok": False, "reason": "disassembly_sequences.json not found"}
        except (json.JSONDecodeError, OSError) as exc:
            return {"ok": False, "reason": f"read error: {exc}"}

        sequences = doc.get("sequences") or {}
        if not sequences:
            return {"ok": False, "reason": "no sequences defined"}

        target = part_uid.strip()
        target_tail = _tail_segments(target, n=2)
        target_token = _component_token(target)

        # Tier 1 — exact match.
        exact = _find_sequence(sequences, lambda step_uid: step_uid == target)
        if exact:
            return _hit(exact, match_type="exact", part_uid=target)

        # Tier 2 — shared trailing segments.
        if target_tail:
            tail = _find_sequence(
                sequences,
                lambda step_uid: _tail_segments(step_uid, n=2) == target_tail,
            )
            if tail:
                return _hit(tail, match_type="trailing_segment", part_uid=target)

        # Tier 3 — sequence-key contains the component token.
        if target_token:
            for key, seq in sequences.items():
                if target_token.lower() in key.lower().replace("_", ""):
                    return _hit((key, seq), match_type="name_hint", part_uid=target)

        return {
            "ok": False,
            "reason": "no matching sequence",
            "part_uid": target,
            "available_sequences": list(sequences.keys()),
        }

    async def run(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            part_uid = str(params["part_uid"])
            profile_id = str(params["vehicle_profile_id"])
        except KeyError as exc:
            return {"ok": False, "error": f"missing param: {exc}"}
        return self.plan(part_uid, profile_id)

    # ── internals ────────────────────────────────────────────────────

    def _load(self, vehicle_profile_id: str) -> dict[str, Any]:
        if vehicle_profile_id not in self._cache:
            path = (
                self._assets_root
                / vehicle_profile_id
                / "disassembly_sequences.json"
            )
            self._cache[vehicle_profile_id] = json.loads(
                path.read_text(encoding="utf-8")
            )
        return self._cache[vehicle_profile_id]


# ── pure helpers ─────────────────────────────────────────────────────


def _tail_segments(part_uid: str, n: int = 2) -> tuple[str, ...]:
    segs = [s for s in part_uid.split(".") if s]
    if len(segs) < n:
        return tuple(segs)
    return tuple(segs[-n:])


def _component_token(part_uid: str) -> str:
    """Pull the 'component' segment (second-to-last) for name matching."""
    segs = [s for s in part_uid.split(".") if s]
    if len(segs) >= 2:
        return segs[-2]
    return segs[-1] if segs else ""


def _find_sequence(
    sequences: dict[str, dict[str, Any]],
    predicate: Any,
) -> tuple[str, dict[str, Any]] | None:
    """Return the first (key, sequence) whose any step part_uid matches predicate."""
    for key, seq in sequences.items():
        for step in seq.get("steps", []) or []:
            for uid in step.get("part_uids") or []:
                if predicate(uid):
                    return key, seq
    return None


def _hit(
    match: tuple[str, dict[str, Any]],
    *,
    match_type: str,
    part_uid: str,
) -> dict[str, Any]:
    key, seq = match
    est = seq.get("estimated_minutes")
    if est is None:
        est = seq.get("estimated_time_min")
    tools = list(seq.get("required_tools") or seq.get("tools_required") or [])
    return {
        "ok": True,
        "sequence_key": key,
        "title": seq.get("title", key),
        "estimated_minutes": est,
        "required_tools": tools,
        "steps": [dict(step) for step in (seq.get("steps") or [])],
        "match_type": match_type,
        "target_part_uid": part_uid,
    }
