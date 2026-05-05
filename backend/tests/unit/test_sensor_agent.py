"""Unit tests for backend.agents.sensor_agent — threshold, z-score, IForest."""
from __future__ import annotations

from datetime import datetime
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from backend.agents.sensor_agent import (
    IFOREST_MIN_SAMPLES,
    Z_SCORE_WINDOW,
    SensorAgent,
    _default_profiles_root,
)
from backend.core.state import empty_state


# ── helpers ──────────────────────────────────────────────────────────


def _reading(pid: str, name: str, value: float, unit: str = "") -> dict[str, Any]:
    return {
        "pid": pid,
        "name": name,
        "value": value,
        "unit": unit,
        "timestamp": time.time(),
    }


def _history_for_pid(
    pid: str, name: str, values: list[float], start_ts: float = 1_000.0
) -> list[dict[str, Any]]:
    return [
        {"pid": pid, "name": name, "value": float(v), "unit": "", "timestamp": start_ts + i}
        for i, v in enumerate(values)
    ]


def _make_agent(**kw: Any) -> SensorAgent:
    return SensorAgent(profiles_root=_default_profiles_root(), **kw)


# ── Method 1: thresholds ─────────────────────────────────────────────


class TestThresholdMethod:
    @pytest.mark.asyncio
    async def test_coolant_120_critical(self) -> None:
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_history"] = _history_for_pid(
            "05",
            "coolant_temp",
            [98.0, 102.0, 106.0, 110.0, 115.0, 118.0],
        )
        state["sensor_readings"] = [_reading("05", "coolant_temp", 120.0, "°C")]

        result = await agent.execute(state)

        assert len(result["anomaly_flags"]) == 1
        a = result["anomaly_flags"][0]
        assert a["type"] == "threshold"
        assert a["severity"] == "critical"
        assert a["value"] == 120.0
        assert a["threshold"] == 115.0
        assert a["band"] == "above_critical_high"
        assert datetime.fromisoformat(a["timestamp"])
        assert a["trend"] == "rising"
        assert "coolant" in (a["name"] or "").lower()
        assert result["next_agent"] == "diagnostic"

    @pytest.mark.asyncio
    async def test_threshold_trend_stable_for_jittering_rpm(self) -> None:
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_history"] = _history_for_pid(
            "0C",
            "rpm",
            [750.0, 748.0, 751.0, 749.0, 750.0],
        )
        state["sensor_readings"] = [_reading("0C", "rpm", 7100.0, "rpm")]

        result = await agent.execute(state)

        assert result["anomaly_flags"][0]["trend"] == "stable"

    @pytest.mark.asyncio
    async def test_threshold_trend_unknown_with_two_history_entries(self) -> None:
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_history"] = _history_for_pid("05", "coolant_temp", [105.0, 110.0])
        state["sensor_readings"] = [_reading("05", "coolant_temp", 120.0, "°C")]

        result = await agent.execute(state)

        assert result["anomaly_flags"][0]["trend"] == "unknown"

    @pytest.mark.asyncio
    async def test_coolant_warning_high(self) -> None:
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_readings"] = [_reading("05", "coolant_temp", 110.0, "°C")]
        result = await agent.execute(state)
        assert result["anomaly_flags"][0]["severity"] == "high"
        assert result["anomaly_flags"][0]["band"] == "above_warning_high"

    @pytest.mark.asyncio
    async def test_coolant_normal_no_anomaly(self) -> None:
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_readings"] = [_reading("05", "coolant_temp", 88.0, "°C")]
        result = await agent.execute(state)
        assert result["anomaly_flags"] == []
        assert result["next_agent"] == "END"

    @pytest.mark.asyncio
    async def test_low_side_critical(self) -> None:
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_readings"] = [_reading("42", "battery_voltage", 11.0, "V")]
        result = await agent.execute(state)
        a = result["anomaly_flags"][0]
        assert a["severity"] == "critical"
        assert a["band"] == "below_critical_low"

    @pytest.mark.asyncio
    async def test_unknown_pid_skipped(self) -> None:
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_readings"] = [_reading("ZZ", "unknown_thing", 99.0)]
        result = await agent.execute(state)
        assert result["anomaly_flags"] == []
        assert result["next_agent"] == "END"


# ── Method 2: z-score ───────────────────────────────────────────────


class TestZScoreMethod:
    @pytest.mark.asyncio
    async def test_rpm_z_score_4point2(self) -> None:
        # μ=2000, σ=200 → outlier value 2840 = z 4.2
        history = _history_for_pid("0C", "rpm", [2000.0 + 200.0 * ((i % 7) - 3) / 3 for i in range(Z_SCORE_WINDOW)])
        # Force exact mean=2000, std≈200 by using a balanced sample
        rng = np.random.default_rng(0)
        values = (2000.0 + 200.0 * rng.standard_normal(Z_SCORE_WINDOW)).tolist()
        # Recenter to enforce mean=2000, std=200 exactly.
        arr = np.asarray(values)
        arr = (arr - arr.mean()) / arr.std(ddof=1) * 200.0 + 2000.0
        history = _history_for_pid("0C", "rpm", arr.tolist())

        outlier_value = 2000.0 + 4.2 * 200.0  # = 2840
        agent = _make_agent(thresholds_override={})  # disable threshold method
        state = empty_state("s")
        state["sensor_history"] = history
        state["sensor_readings"] = [_reading("0C", "rpm", outlier_value, "rpm")]
        result = await agent.execute(state)

        anomalies = [a for a in result["anomaly_flags"] if a["type"] == "z_score"]
        assert len(anomalies) == 1
        a = anomalies[0]
        assert a["z_score"] == pytest.approx(4.2, abs=1e-6)
        assert a["mean"] == pytest.approx(2000.0, abs=1e-6)
        assert a["std"] == pytest.approx(200.0, abs=1e-6)
        assert datetime.fromisoformat(a["timestamp"])
        assert a["trend"] in {"rising", "falling", "stable"}
        assert result["next_agent"] == "diagnostic"

    @pytest.mark.asyncio
    async def test_zscore_skipped_below_window(self) -> None:
        history = _history_for_pid("0C", "rpm", [2000.0] * 50)
        agent = _make_agent(thresholds_override={})
        state = empty_state("s")
        state["sensor_history"] = history
        state["sensor_readings"] = [_reading("0C", "rpm", 9999.0, "rpm")]
        result = await agent.execute(state)
        assert all(a["type"] != "z_score" for a in result["anomaly_flags"])

    @pytest.mark.asyncio
    async def test_zscore_within_band_no_flag(self) -> None:
        rng = np.random.default_rng(1)
        arr = (2000.0 + 200.0 * rng.standard_normal(Z_SCORE_WINDOW))
        arr = (arr - arr.mean()) / arr.std(ddof=1) * 200.0 + 2000.0
        history = _history_for_pid("0C", "rpm", arr.tolist())

        agent = _make_agent(thresholds_override={})
        state = empty_state("s")
        state["sensor_history"] = history
        state["sensor_readings"] = [_reading("0C", "rpm", 2100.0, "rpm")]  # z=0.5
        result = await agent.execute(state)
        assert all(a["type"] != "z_score" for a in result["anomaly_flags"])

    @pytest.mark.asyncio
    async def test_zscore_zero_std_skipped(self) -> None:
        history = _history_for_pid("0C", "rpm", [2000.0] * Z_SCORE_WINDOW)
        agent = _make_agent(thresholds_override={})
        state = empty_state("s")
        state["sensor_history"] = history
        state["sensor_readings"] = [_reading("0C", "rpm", 9999.0, "rpm")]
        result = await agent.execute(state)
        assert all(a["type"] != "z_score" for a in result["anomaly_flags"])


# ── Method 3: Isolation Forest ───────────────────────────────────────


class TestIsolationForestMethod:
    @pytest.mark.asyncio
    async def test_iforest_catches_synthetic_outlier(self) -> None:
        rng = np.random.default_rng(7)
        n = IFOREST_MIN_SAMPLES + 20  # > 200
        # Two correlated normal columns
        col_a = rng.normal(loc=2000.0, scale=200.0, size=n)
        col_b = rng.normal(loc=85.0, scale=5.0, size=n)
        history: list[dict[str, Any]] = []
        for i in range(n):
            history.append(
                {"pid": "0C", "name": "rpm", "value": float(col_a[i]), "timestamp": 1_000.0 + i}
            )
            history.append(
                {"pid": "05", "name": "coolant_temp", "value": float(col_b[i]), "timestamp": 1_000.0 + i}
            )

        # Outlier: rpm=9000, coolant=200 — far outside both clusters
        readings = [
            _reading("0C", "rpm", 9000.0, "rpm"),
            _reading("05", "coolant_temp", 200.0, "°C"),
        ]
        agent = _make_agent(thresholds_override={})  # focus on IForest only
        state = empty_state("s")
        state["sensor_history"] = history
        state["sensor_readings"] = readings
        result = await agent.execute(state)

        if_anoms = [a for a in result["anomaly_flags"] if a["type"] == "isolation_forest"]
        assert len(if_anoms) == 1
        assert if_anoms[0]["n_features"] == 2
        assert if_anoms[0]["n_samples"] >= IFOREST_MIN_SAMPLES
        assert "score" in if_anoms[0]
        assert datetime.fromisoformat(if_anoms[0]["timestamp"])
        assert if_anoms[0]["trend"] == "unknown"
        assert result["next_agent"] == "diagnostic"

    @pytest.mark.asyncio
    async def test_iforest_skipped_below_threshold(self) -> None:
        history = _history_for_pid("0C", "rpm", [2000.0] * 150)
        agent = _make_agent(thresholds_override={})
        state = empty_state("s")
        state["sensor_history"] = history
        state["sensor_readings"] = [_reading("0C", "rpm", 9999.0, "rpm")]
        result = await agent.execute(state)
        assert all(a["type"] != "isolation_forest" for a in result["anomaly_flags"])

    @pytest.mark.asyncio
    async def test_iforest_audits_partial_history_gap_reason(self) -> None:
        history: list[dict[str, Any]] = []
        for i in range(150):
            ts = 2_000.0 + i
            history.append({"pid": "0C", "name": "rpm", "value": 2000.0 + i, "timestamp": ts})
            if i < 80:
                history.append({"pid": "05", "name": "coolant_temp", "value": 85.0, "timestamp": ts})

        agent = _make_agent(thresholds_override={})
        state = empty_state("s")
        state["sensor_history"] = history
        state["sensor_readings"] = [
            _reading("0C", "rpm", 2500.0, "rpm"),
            _reading("05", "coolant_temp", 90.0, "°C"),
        ]

        await agent.execute(state)

        reason = state["audit_log"][-1]["outputs"]["iforest_skip_reason"]
        assert "IsolationForest skipped: 80 complete rows out of 230 total" in reason
        assert "200 required" in reason
        assert "PIDs have gaps" in reason
        assert "05" in reason

    @pytest.mark.asyncio
    async def test_iforest_audit_reason_is_none_when_complete_history_runs(self) -> None:
        history: list[dict[str, Any]] = []
        for i in range(250):
            ts = 3_000.0 + i
            history.append({"pid": "0C", "name": "rpm", "value": 2000.0 + i, "timestamp": ts})
            history.append({"pid": "05", "name": "coolant_temp", "value": 85.0, "timestamp": ts})

        agent = _make_agent(thresholds_override={})
        state = empty_state("s")
        state["sensor_history"] = history
        state["sensor_readings"] = [
            _reading("0C", "rpm", 2100.0, "rpm"),
            _reading("05", "coolant_temp", 86.0, "°C"),
        ]

        await agent.execute(state)

        assert state["audit_log"][-1]["outputs"]["iforest_skip_reason"] is None


# ── routing + audit ──────────────────────────────────────────────────


class TestRouting:
    @pytest.mark.asyncio
    async def test_normal_readings_route_to_end(self) -> None:
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_readings"] = [
            _reading("05", "coolant_temp", 88.0, "°C"),
            _reading("0C", "rpm", 1500.0, "rpm"),
        ]
        result = await agent.execute(state)
        assert result["anomaly_flags"] == []
        assert result["next_agent"] == "END"

    @pytest.mark.asyncio
    async def test_any_anomaly_routes_to_diagnostic(self) -> None:
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_readings"] = [_reading("05", "coolant_temp", 130.0, "°C")]
        result = await agent.execute(state)
        assert result["next_agent"] == "diagnostic"
        assert len(result["anomaly_flags"]) >= 1

    @pytest.mark.asyncio
    async def test_audit_entry_has_per_method_counts(self) -> None:
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_readings"] = [_reading("05", "coolant_temp", 130.0, "°C")]
        await agent.execute(state)
        entry = state["audit_log"][-1]
        assert entry["agent"] == "sensor"
        assert entry["action"] == "sensor_check"
        assert entry["outputs"]["threshold_anomalies"] == 1
        assert entry["outputs"]["zscore_anomalies"] == 0
        assert entry["outputs"]["iforest_anomalies"] == 0
        assert entry["outputs"]["next_agent"] == "diagnostic"

    @pytest.mark.asyncio
    async def test_short_history_methods_skip_gracefully(self) -> None:
        # 50 history points → both z-score and IForest should skip,
        # but threshold still fires.
        history = _history_for_pid("0C", "rpm", [2000.0 + i for i in range(50)])
        agent = _make_agent()
        state = empty_state("s")
        state["vehicle_profile_id"] = "generic_dev_vehicle"
        state["sensor_history"] = history
        state["sensor_readings"] = [_reading("05", "coolant_temp", 130.0, "°C")]
        result = await agent.execute(state)
        entry = state["audit_log"][-1]
        assert entry["outputs"]["zscore_anomalies"] == 0
        assert entry["outputs"]["iforest_anomalies"] == 0
        assert entry["outputs"]["threshold_anomalies"] == 1


# ── profile loading ─────────────────────────────────────────────────


class TestProfileLoading:
    def test_loads_toyota_thresholds(self) -> None:
        agent = _make_agent()
        thresholds = agent._load_thresholds("generic_dev_vehicle")
        assert "coolant_temp" in thresholds
        assert thresholds["coolant_temp"]["critical_high"] == 115

    def test_missing_profile_returns_empty(self, tmp_path: Path) -> None:
        agent = SensorAgent(profiles_root=tmp_path)
        assert agent._load_thresholds("no_such_vehicle") == {}

    def test_thresholds_override_used(self) -> None:
        override = {
            "coolant_temp": {
                "pid": "05",
                "name": "coolant_temp",
                "warning_high": 100,
                "critical_high": 110,
            }
        }
        agent = SensorAgent(thresholds_override=override)
        assert agent._load_thresholds("anything") is override
