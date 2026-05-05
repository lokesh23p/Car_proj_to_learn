"""Feature extraction for deterministic RUL estimators."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

from backend.core.state import SensorReading


@dataclass(frozen=True)
class SignalFeatures:
    """Compact rolling statistics for one PID/signal."""

    key: str
    count: int
    latest: float
    mean: float
    minimum: float
    maximum: float
    stddev: float
    slope: float
    time_below_warning: float
    time_above_warning: float
    time_above_critical: float


WARNING_BANDS: dict[str, tuple[float | None, float | None, float | None]] = {
    "BATTERY": (12.0, None, None),
    "COOLANT_TEMP": (None, 100.0, 110.0),
    "ENGINE_LOAD": (None, 80.0, 95.0),
    "FUEL_TRIM": (None, 15.0, 25.0),
    "RPM": (None, 5500.0, 6500.0),
}


def extract_features(readings: Iterable[SensorReading]) -> dict[str, SignalFeatures]:
    """Group sensor readings by normalized PID/name and compute simple features."""
    grouped: dict[str, list[SensorReading]] = {}
    for reading in readings:
        key = normalize_signal_key(reading)
        if not key:
            continue
        grouped.setdefault(key, []).append(reading)

    features: dict[str, SignalFeatures] = {}
    for key, items in grouped.items():
        sorted_items = sorted(items, key=lambda r: float(r.get("timestamp", 0.0)))
        values = [float(r.get("value", 0.0)) for r in sorted_items]
        timestamps = [float(r.get("timestamp", 0.0)) for r in sorted_items]
        low_warning, high_warning, high_critical = WARNING_BANDS.get(
            key, (None, None, None)
        )
        features[key] = SignalFeatures(
            key=key,
            count=len(values),
            latest=values[-1],
            mean=sum(values) / len(values),
            minimum=min(values),
            maximum=max(values),
            stddev=_stddev(values),
            slope=_slope(values, timestamps),
            time_below_warning=_time_matching(values, timestamps, low_warning, "below"),
            time_above_warning=_time_matching(values, timestamps, high_warning, "above"),
            time_above_critical=_time_matching(values, timestamps, high_critical, "above"),
        )
    return features


def normalize_signal_key(reading: SensorReading) -> str:
    """Normalize simulator PIDs and human names to stable estimator keys."""
    raw = str(reading.get("pid") or reading.get("name") or "").strip().upper()
    name = str(reading.get("name") or "").strip().upper()
    text = f"{raw} {name}"

    if raw in {"BATTERY", "BATTERY_VOLTAGE", "CONTROL_MODULE_VOLTAGE", "42"}:
        return "BATTERY"
    if raw in {"COOLANT_TEMP", "ENGINE_COOLANT_TEMP", "05"} or "COOLANT" in text:
        return "COOLANT_TEMP"
    if raw in {"ENGINE_LOAD", "LOAD", "04"} or "ENGINE LOAD" in text:
        return "ENGINE_LOAD"
    if raw in {"RPM", "ENGINE_RPM", "0C"} or "RPM" in text:
        return "RPM"
    if raw in {"FUEL_TRIM", "STFT", "SHORT_FUEL_TRIM", "06"} or "FUEL TRIM" in text:
        return "FUEL_TRIM"
    if "O2" in text or "OXYGEN" in text or raw.startswith("O2_"):
        return "O2_SENSOR"
    return raw


def _stddev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))


def _slope(values: list[float], timestamps: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    dt = timestamps[-1] - timestamps[0]
    if dt == 0:
        dt = float(len(values) - 1)
    return (values[-1] - values[0]) / dt if dt else 0.0


def _time_matching(
    values: list[float],
    timestamps: list[float],
    threshold: float | None,
    direction: str,
) -> float:
    if threshold is None or len(values) < 2:
        return 0.0
    total = 0.0
    for idx in range(1, len(values)):
        prev_value = values[idx - 1]
        delta = max(0.0, timestamps[idx] - timestamps[idx - 1]) or 1.0
        if direction == "below" and prev_value < threshold:
            total += delta
        elif direction == "above" and prev_value > threshold:
            total += delta
    return total
