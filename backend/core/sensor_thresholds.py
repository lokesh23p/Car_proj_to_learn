"""Shared sensor threshold loading for agents and live bridge streams."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_SENSOR_THRESHOLDS: dict[str, dict[str, Any]] = {
    "coolant_temp": {
        "pid": "05",
        "name": "Coolant Temp",
        "unit": "°C",
        "warning_high": 100.0,
        "critical_high": 110.0,
    },
    "rpm": {
        "pid": "0C",
        "name": "Engine RPM",
        "unit": "rpm",
        "warning_high": 5500.0,
        "critical_high": 6500.0,
    },
    "battery_voltage": {
        "pid": "42",
        "name": "Battery Voltage",
        "unit": "V",
        "warning_low": 12.0,
        "critical_low": 11.5,
    },
    "short_fuel_trim": {
        "pid": "06",
        "name": "Short Fuel Trim",
        "unit": "%",
        "warning_high": 15.0,
        "critical_high": 25.0,
        "warning_low": -15.0,
        "critical_low": -25.0,
    },
    "engine_load": {
        "pid": "04",
        "name": "Engine Load",
        "unit": "%",
        "warning_high": 80.0,
        "critical_high": 95.0,
    },
}


def default_profiles_root() -> Path:
    """Locate ``backend/vehicle_profiles`` regardless of cwd."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "backend" / "vehicle_profiles"
        if candidate.exists():
            return candidate
    return here.parents[1] / "vehicle_profiles"


def load_profile_thresholds(
    profile_id: str,
    *,
    profiles_root: Path | None = None,
    cache: dict[str, dict[str, dict[str, Any]]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Load ``sensor_thresholds`` for a vehicle profile, with optional cache."""
    if not profile_id:
        return {}
    if cache is not None and profile_id in cache:
        return cache[profile_id]

    root = profiles_root or default_profiles_root()
    path = root / f"{profile_id}.yaml"
    if not path.exists():
        logger.warning("vehicle profile not found: %s", path)
        thresholds: dict[str, dict[str, Any]] = {}
    else:
        try:
            import yaml

            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception as exc:  # noqa: BLE001
            logger.warning("could not read profile %s: %s", path, exc)
            thresholds = {}
        else:
            thresholds = data.get("sensor_thresholds") or {}

    if cache is not None:
        cache[profile_id] = thresholds
    return thresholds

