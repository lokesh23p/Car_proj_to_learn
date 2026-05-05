"""Unit tests for deterministic RUL feature extraction and estimators."""
from __future__ import annotations

import pytest

from backend.core.state import empty_state
from backend.predictive.rul_engine import estimate_rul, rul_source_from_env


def _reading(pid: str, name: str, value: float, timestamp: float, unit: str = "") -> dict:
    return {"pid": pid, "name": name, "value": value, "timestamp": timestamp, "unit": unit}


def test_nominal_battery_voltage_returns_high_confidence_estimate() -> None:
    state = empty_state("rul-battery")
    state["sensor_history"] = [
        _reading("BATTERY", "Battery V", 14.1, float(i), "V") for i in range(20)
    ]

    estimates = estimate_rul(state)
    battery = next(e for e in estimates if e["part_uid"] == "PWR.ELEC.BATTERY")

    assert battery["component"] == "Battery / Alternator"
    assert battery["health_score"] >= 0.85
    assert battery["confidence"] >= 0.80
    assert battery["degradation_trend"] == "stable"


def test_low_battery_voltage_marks_degrading() -> None:
    state = empty_state("rul-battery-low")
    state["sensor_history"] = [
        _reading("BATTERY", "Battery V", 11.8, float(i), "V") for i in range(20)
    ]

    estimates = estimate_rul(state)
    battery = next(e for e in estimates if e["part_uid"] == "PWR.ELEC.BATTERY")

    assert battery["health_score"] < 0.70
    assert battery["degradation_trend"] in {"degrading", "critical"}
    assert battery["confidence"] >= 0.80


def test_missing_catalyst_signals_returns_insufficient_data() -> None:
    state = empty_state("rul-catalyst-missing")
    state["sensor_history"] = [
        _reading("COOLANT_TEMP", "Coolant Temp", 88.0, float(i), "C") for i in range(20)
    ]

    estimates = estimate_rul(state)
    catalyst = next(e for e in estimates if e["part_uid"] == "PWR.EXH.CAT")

    assert catalyst["confidence"] < 0.60
    assert catalyst["degradation_trend"] == "insufficient_data"


def test_misfire_dtc_degrades_spark_plug_health() -> None:
    state = empty_state("rul-spark")
    state["dtc_codes"] = [
        {"code": "P0301", "description": "Cylinder 1 misfire", "severity": "warning"}
    ]
    state["sensor_history"] = [
        _reading("RPM", "Engine RPM", 800 + ((-1) ** i) * 120, float(i), "rpm")
        for i in range(30)
    ]

    estimates = estimate_rul(state)
    spark = next(e for e in estimates if e["part_uid"] == "PWR.ENG.IGN.SPARK_PLUGS")

    assert spark["health_score"] < 0.75
    assert spark["confidence"] >= 0.70
    assert spark["degradation_trend"] == "degrading"


def test_mock_source_returns_visible_demo_estimates_without_sensor_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTODIAG_RUL_SOURCE", "mock")
    state = empty_state("rul-mock")

    estimates = estimate_rul(state)

    assert len(estimates) >= 5
    assert all(e["confidence"] >= 0.60 for e in estimates)
    assert {e["degradation_trend"] for e in estimates} >= {"stable", "degrading"}
    assert all(e["model"] == "mock_demo" for e in estimates)


def test_rul_source_defaults_to_real(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTODIAG_RUL_SOURCE", raising=False)
    assert rul_source_from_env() == "real"
