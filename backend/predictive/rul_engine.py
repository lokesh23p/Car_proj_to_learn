"""Deterministic Remaining Useful Life estimators for V1 predictive maintenance."""
from __future__ import annotations

import os
from typing import Callable

from backend.core.state import DiagnosticState, RulEstimate
from backend.predictive.features import SignalFeatures, extract_features

MODEL_NAME = "heuristic_weibull_proxy"
MOCK_MODEL_NAME = "mock_demo"
RUL_SOURCE_ENV = "AUTODIAG_RUL_SOURCE"


def estimate_rul(state: DiagnosticState) -> list[RulEstimate]:
    """Estimate component health from the current diagnostic state's telemetry."""
    if rul_source_from_env() == "mock":
        return mock_rul_estimates()

    readings = list(state.get("sensor_history") or [])
    readings.extend(state.get("sensor_readings") or [])
    features = extract_features(readings)

    estimators: tuple[Callable[[DiagnosticState, dict[str, SignalFeatures]], RulEstimate], ...] = (
        _battery_estimate,
        _coolant_estimate,
        _engine_oil_proxy_estimate,
        _catalyst_estimate,
        _spark_plug_estimate,
    )
    return [estimator(state, features) for estimator in estimators]


def rul_source_from_env() -> str:
    """Return the active RUL data source: ``real`` by default, or ``mock``."""
    value = os.getenv(RUL_SOURCE_ENV, "real").strip().lower()
    if value in {"mock", "demo", "dummy", "fake", "1", "true", "yes", "on"}:
        return "mock"
    return "real"


def mock_rul_estimates() -> list[RulEstimate]:
    """High-confidence demo estimates for UI development without history."""
    return [
        _mock_estimate(
            "PWR.ELEC.BATTERY",
            "Battery / Alternator",
            "electrical",
            0.82,
            420,
            0.91,
            "stable",
            "Demo: charging system healthy; validate with real voltage history.",
        ),
        _mock_estimate(
            "PWR.COOL.SYSTEM",
            "Coolant System",
            "cooling",
            0.68,
            260,
            0.87,
            "degrading",
            "Demo: inspect coolant level and thermostat response.",
        ),
        _mock_estimate(
            "PWR.ENG.OIL",
            "Engine Oil Stress Proxy",
            "engine",
            0.74,
            240,
            0.80,
            "degrading",
            "Demo: oil stress proxy elevated; confirm with oil temp/pressure.",
        ),
        _mock_estimate(
            "PWR.EXH.CAT",
            "Catalytic Converter",
            "exhaust",
            0.57,
            400,
            0.76,
            "degrading",
            "Demo: compare upstream/downstream O2 response when available.",
        ),
        _mock_estimate(
            "PWR.ENG.IGN.SPARK_PLUGS",
            "Spark Plugs",
            "ignition",
            0.88,
            396,
            0.89,
            "stable",
            "Demo: ignition health appears nominal.",
        ),
    ]


def _mock_estimate(
    part_uid: str,
    component: str,
    subsystem: str,
    health: float,
    rul_hours: int,
    confidence: float,
    trend: str,
    recommendation: str,
) -> RulEstimate:
    return {
        "part_uid": part_uid,
        "component": component,
        "subsystem": subsystem,
        "health_score": health,
        "rul_hours": rul_hours,
        "confidence": confidence,
        "degradation_trend": trend,  # type: ignore[typeddict-item]
        "next_service_recommendation": recommendation,
        "model": MOCK_MODEL_NAME,
    }


def _battery_estimate(
    _state: DiagnosticState, features: dict[str, SignalFeatures]
) -> RulEstimate:
    signal = features.get("BATTERY")
    if signal is None:
        return _insufficient("PWR.ELEC.BATTERY", "Battery / Alternator", "electrical")

    low_fraction = _fraction(signal.time_below_warning, signal.count)
    voltage_penalty = _clamp((12.6 - signal.latest) / 2.0, 0.0, 0.55)
    volatility_penalty = _clamp(signal.stddev / 1.2, 0.0, 0.25)
    low_penalty = _clamp(low_fraction * 0.35, 0.0, 0.35)
    health = _clamp(0.94 - voltage_penalty - volatility_penalty - low_penalty, 0.05, 0.98)
    confidence = _confidence(signal.count, base=0.62, ceiling=0.92)
    trend = _trend(health)
    recommendation = (
        "Test battery and alternator output soon"
        if health < 0.65
        else "Monitor charging voltage during next scan"
    )
    return _estimate(
        "PWR.ELEC.BATTERY",
        "Battery / Alternator",
        "electrical",
        health,
        confidence,
        trend,
        recommendation,
        nominal_hours=600,
    )


def _coolant_estimate(
    _state: DiagnosticState, features: dict[str, SignalFeatures]
) -> RulEstimate:
    signal = features.get("COOLANT_TEMP")
    if signal is None:
        return _insufficient("PWR.COOL.SYSTEM", "Coolant System", "cooling")

    overheat_fraction = _fraction(signal.time_above_warning, signal.count)
    critical_fraction = _fraction(signal.time_above_critical, signal.count)
    temp_penalty = _clamp((signal.latest - 92.0) / 45.0, 0.0, 0.40)
    trend_penalty = _clamp(signal.slope / 1.5, 0.0, 0.20)
    health = _clamp(
        0.95 - temp_penalty - overheat_fraction * 0.35 - critical_fraction * 0.30 - trend_penalty,
        0.05,
        0.98,
    )
    confidence = _confidence(signal.count, base=0.58, ceiling=0.90)
    trend = _trend(health)
    return _estimate(
        "PWR.COOL.SYSTEM",
        "Coolant System",
        "cooling",
        health,
        confidence,
        trend,
        "Inspect thermostat, fan operation, and coolant level" if health < 0.70 else "Cooling behavior is stable",
        nominal_hours=500,
    )


def _engine_oil_proxy_estimate(
    _state: DiagnosticState, features: dict[str, SignalFeatures]
) -> RulEstimate:
    load = features.get("ENGINE_LOAD")
    rpm = features.get("RPM")
    coolant = features.get("COOLANT_TEMP")
    available = [s for s in (load, rpm, coolant) if s is not None]
    if not available:
        return _insufficient("PWR.ENG.OIL", "Engine Oil Stress Proxy", "engine")

    load_penalty = _clamp(((load.mean if load else 35.0) - 55.0) / 80.0, 0.0, 0.25)
    rpm_penalty = _clamp(((rpm.mean if rpm else 1800.0) - 3000.0) / 6000.0, 0.0, 0.20)
    coolant_penalty = _clamp(((coolant.mean if coolant else 88.0) - 96.0) / 45.0, 0.0, 0.25)
    health = _clamp(0.88 - load_penalty - rpm_penalty - coolant_penalty, 0.10, 0.95)
    confidence = min(0.78, 0.46 + 0.10 * len(available))
    return _estimate(
        "PWR.ENG.OIL",
        "Engine Oil Stress Proxy",
        "engine",
        health,
        confidence,
        _trend(health),
        "Use direct oil pressure/temp for higher confidence" if confidence < 0.80 else "Oil stress proxy is stable",
        nominal_hours=350,
    )


def _catalyst_estimate(
    _state: DiagnosticState, features: dict[str, SignalFeatures]
) -> RulEstimate:
    fuel_trim = features.get("FUEL_TRIM")
    oxygen = features.get("O2_SENSOR")
    if fuel_trim is None and oxygen is None:
        return _insufficient("PWR.EXH.CAT", "Catalytic Converter", "exhaust")

    fuel_penalty = _clamp((abs(fuel_trim.mean) - 8.0) / 35.0, 0.0, 0.35) if fuel_trim else 0.0
    oxygen_penalty = _clamp((oxygen.stddev - 0.25) / 1.5, 0.0, 0.30) if oxygen else 0.0
    health = _clamp(0.90 - fuel_penalty - oxygen_penalty, 0.10, 0.95)
    confidence = 0.72 if fuel_trim and oxygen else 0.58
    return _estimate(
        "PWR.EXH.CAT",
        "Catalytic Converter",
        "exhaust",
        health,
        confidence,
        "insufficient_data" if confidence < 0.60 else _trend(health),
        "Compare upstream/downstream O2 sensors for higher confidence",
        nominal_hours=700,
    )


def _spark_plug_estimate(
    state: DiagnosticState, features: dict[str, SignalFeatures]
) -> RulEstimate:
    rpm = features.get("RPM")
    dtc_codes = [str(d.get("code", "")).upper() for d in state.get("dtc_codes") or []]
    has_misfire = any(code.startswith("P030") for code in dtc_codes)
    if rpm is None and not has_misfire:
        return _insufficient("PWR.ENG.IGN.SPARK_PLUGS", "Spark Plugs", "ignition")

    jitter_penalty = _clamp(((rpm.stddev if rpm else 0.0) - 60.0) / 500.0, 0.0, 0.25)
    misfire_penalty = 0.30 if has_misfire else 0.0
    health = _clamp(0.88 - jitter_penalty - misfire_penalty, 0.08, 0.95)
    confidence = _clamp((0.55 if rpm else 0.45) + (0.25 if has_misfire else 0.0), 0.0, 0.88)
    return _estimate(
        "PWR.ENG.IGN.SPARK_PLUGS",
        "Spark Plugs",
        "ignition",
        health,
        confidence,
        _trend(health),
        "Inspect plugs, coils, and cylinder-specific misfire counters" if has_misfire else "Ignition behavior is stable",
        nominal_hours=450,
    )


def _estimate(
    part_uid: str,
    component: str,
    subsystem: str,
    health: float,
    confidence: float,
    trend: str,
    recommendation: str,
    *,
    nominal_hours: int,
) -> RulEstimate:
    return {
        "part_uid": part_uid,
        "component": component,
        "subsystem": subsystem,
        "health_score": round(health, 3),
        "rul_hours": int(round(max(0.0, health) * nominal_hours)),
        "confidence": round(_clamp(confidence, 0.0, 0.95), 3),
        "degradation_trend": trend,  # type: ignore[typeddict-item]
        "next_service_recommendation": recommendation,
        "model": MODEL_NAME,
    }


def _insufficient(part_uid: str, component: str, subsystem: str) -> RulEstimate:
    return _estimate(
        part_uid,
        component,
        subsystem,
        1.0,
        0.25,
        "insufficient_data",
        "More sensor history is required before surfacing this RUL estimate",
        nominal_hours=0,
    )


def _trend(health: float) -> str:
    if health < 0.35:
        return "critical"
    if health < 0.75:
        return "degrading"
    return "stable"


def _confidence(count: int, *, base: float, ceiling: float) -> float:
    return min(ceiling, base + min(count, 30) / 30.0 * 0.30)


def _fraction(duration: float, count: int) -> float:
    if count <= 1:
        return 0.0
    return _clamp(duration / float(count - 1), 0.0, 1.0)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
