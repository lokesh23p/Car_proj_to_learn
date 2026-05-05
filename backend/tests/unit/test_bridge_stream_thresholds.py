"""Unit tests for bridge live-stream threshold evaluation."""
from __future__ import annotations

import logging

from backend.core import bridge


def test_stream_thresholds_use_session_vehicle_profile(monkeypatch) -> None:
    def fake_load(profile_id: str):
        assert profile_id == "generic_dev_vehicle"
        return {
            "coolant_temp": {
                "pid": "05",
                "name": "Coolant Temp",
                "unit": "°C",
                "warning_high": 100.0,
                "critical_high": 115.0,
            }
        }

    monkeypatch.setattr(bridge, "load_profile_thresholds", fake_load)
    session: dict[str, object] = {"vehicle_profile_id": "generic_dev_vehicle"}

    anomaly_flags, critical_alerts = bridge._check_stream_thresholds(
        {"COOLANT_TEMP": 112.0},
        session,
    )

    assert anomaly_flags == ["COOLANT_TEMP"]
    assert critical_alerts == []
    assert "stream_thresholds" in session


def test_stream_thresholds_fall_back_and_warn_without_profile(caplog) -> None:
    session: dict[str, object] = {}

    with caplog.at_level(logging.WARNING):
        anomaly_flags, critical_alerts = bridge._check_stream_thresholds(
            {"BATTERY": 11.4},
            session,
        )

    assert anomaly_flags == ["BATTERY"]
    assert critical_alerts == ["Battery Voltage 11.4V (critical)"]
    assert "Using default thresholds — no vehicle profile loaded" in caplog.text


def test_stream_threshold_details_include_threshold_metadata() -> None:
    session: dict[str, object] = {}

    anomaly_flags, critical_alerts = bridge._evaluate_stream_thresholds(
        {"BATTERY": 11.4},
        session,
    )

    assert anomaly_flags == ["BATTERY"]
    assert critical_alerts["BATTERY"]["sensor_name"] == "Battery Voltage"
    assert critical_alerts["BATTERY"]["value"] == 11.4
    assert critical_alerts["BATTERY"]["threshold"] == 11.5
    assert critical_alerts["BATTERY"]["unit"] == "V"


def test_log_new_stream_critical_alerts_appends_audit_entries_once() -> None:
    session: dict[str, object] = {"audit_log": []}
    alert = {
        "pid": "BATTERY",
        "sensor_name": "Battery Voltage",
        "value": 11.4,
        "threshold": 11.5,
        "unit": "V",
        "band": "below_critical_low",
    }

    bridge._log_new_stream_critical_alerts(session, {"BATTERY": alert}, {"BATTERY"})
    bridge._log_new_stream_critical_alerts(session, {"BATTERY": alert}, set())

    audit_log = session["audit_log"]
    assert isinstance(audit_log, list)
    assert len(audit_log) == 1
    assert audit_log[0]["agent"] == "sensor_stream"
    assert audit_log[0]["action"] == "critical_alert"
    assert audit_log[0]["outputs"]["pid"] == "BATTERY"


def test_stream_thresholds_cache_profile_load_per_session(monkeypatch) -> None:
    loads: list[str] = []

    def fake_load(profile_id: str):
        loads.append(profile_id)
        return {
            "coolant_temp": {
                "pid": "05",
                "name": "Coolant Temp",
                "unit": "°C",
                "warning_high": 100.0,
                "critical_high": 115.0,
            }
        }

    monkeypatch.setattr(bridge, "load_profile_thresholds", fake_load)
    session: dict[str, object] = {"vehicle_profile_id": "test_vehicle"}

    bridge._check_stream_thresholds({"COOLANT_TEMP": 101.0}, session)
    bridge._check_stream_thresholds({"COOLANT_TEMP": 102.0}, session)

    assert loads == ["test_vehicle"]
