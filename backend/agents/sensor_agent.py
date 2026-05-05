"""Sensor agent — three layered anomaly-detection methods.

Per ``langgraph-agents`` skill §"Topology" the sensor agent is one of four
specialists below the supervisor. It is the **deterministic** branch: no LLM
call, no graph query — pure statistics over the live and historical PID
streams already in ``DiagnosticState``.

Detection layers, applied in order:

1. **Threshold alerting** — vehicle-profile YAML defines per-PID
   ``warning_*`` / ``critical_*`` bands. Every live reading is compared
   against its band and tagged ``severity = "high" | "critical"``.
2. **Z-score on rolling window** — when at least 100 historical samples
   exist for a given PID, compute μ and σ over the last 100, then flag the
   live reading if ``|z| > 3``.
3. **Isolation Forest (PyOD)** — when the history contains at least 200
   aligned multivariate samples (one row per shared timestamp), fit
   :class:`pyod.models.iforest.IForest` with ``contamination=0.05`` and
   score the current reading vector. ``predict() == 1`` flags an anomaly.

If any layer fires, the agent routes to ``diagnostic`` so the LLM can
reason about root cause. Otherwise it terminates the graph hop with
``next_agent = "END"``.
"""
from __future__ import annotations

from datetime import UTC, datetime
import logging
import math
import time
from pathlib import Path
from typing import Any

from backend.core.interfaces.agent_interface import AgentInterface
from backend.core.sensor_thresholds import default_profiles_root, load_profile_thresholds
from backend.core.state import DiagnosticState

logger = logging.getLogger("autodiag.agents.sensor")


Z_SCORE_WINDOW = 100
Z_SCORE_THRESHOLD = 3.0
IFOREST_MIN_SAMPLES = 200
IFOREST_CONTAMINATION = 0.05
IFOREST_RANDOM_STATE = 42


def _detection_timestamp() -> str:
    """Return the UTC ISO time when an anomaly is detected."""
    return datetime.now(UTC).replace(tzinfo=None).isoformat()


# ── path helpers ─────────────────────────────────────────────────────


def _default_profiles_root() -> Path:
    """Backward-compatible alias for the shared profile root helper."""
    return default_profiles_root()


# ── agent ────────────────────────────────────────────────────────────


class SensorAgent(AgentInterface):
    """Threshold + z-score + IsolationForest anomaly detector."""

    name = "sensor"

    def __init__(
        self,
        llm: Any | None = None,
        tools: dict[str, Any] | None = None,
        profiles_root: Path | None = None,
        thresholds_override: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(llm=llm, tools=tools)
        self._profiles_root = profiles_root or _default_profiles_root()
        self._threshold_cache: dict[str, dict[str, dict[str, Any]]] = {}
        if thresholds_override is not None:
            self._threshold_cache["__override__"] = thresholds_override
            self._force_override = True
        else:
            self._force_override = False

    async def execute(self, state: DiagnosticState) -> DiagnosticState:
        start = time.time()
        readings = list(state.get("sensor_readings") or [])
        history = list(state.get("sensor_history") or [])
        profile_id = state.get("vehicle_profile_id") or ""

        thresholds = self._load_thresholds(profile_id)

        anomalies: list[dict[str, Any]] = []

        threshold_anoms = _threshold_check(readings, thresholds, history)
        anomalies.extend(threshold_anoms)

        z_anoms: list[dict[str, Any]] = []
        zscore_skip_reason: str | None = None
        if len(history) >= Z_SCORE_WINDOW:
            z_anoms = _zscore_check(readings, history)
            anomalies.extend(z_anoms)
        else:
            zscore_skip_reason = (
                f"Z-score skipped: {len(history)} history samples "
                f"({Z_SCORE_WINDOW} required)"
            )
            logger.info(zscore_skip_reason)

        if_anoms: list[dict[str, Any]] = []
        if_anoms, iforest_skip_reason = _isolation_forest_check(readings, history)
        anomalies.extend(if_anoms)

        state["anomaly_flags"] = list(state.get("anomaly_flags") or []) + anomalies
        next_agent = "diagnostic" if anomalies else "END"
        state["next_agent"] = next_agent  # type: ignore[typeddict-item]

        state.setdefault("audit_log", []).append(
            {
                "timestamp": start,
                "agent": self.name,
                "action": "sensor_check",
                "inputs": {
                    "reading_count": len(readings),
                    "history_count": len(history),
                    "vehicle_profile_id": profile_id,
                },
                "outputs": {
                    "threshold_anomalies": len(threshold_anoms),
                    "zscore_anomalies": len(z_anoms),
                    "iforest_anomalies": len(if_anoms),
                    "zscore_skip_reason": zscore_skip_reason,
                    "iforest_skip_reason": iforest_skip_reason,
                    "total_anomalies": len(anomalies),
                    "next_agent": next_agent,
                },
            }
        )
        logger.info(
            "sensor checked readings=%d history=%d → anomalies=%d (t=%d z=%d if=%d)",
            len(readings),
            len(history),
            len(anomalies),
            len(threshold_anoms),
            len(z_anoms),
            len(if_anoms),
        )
        return state

    # ── threshold loading ───────────────────────────────────────────

    def _load_thresholds(self, profile_id: str) -> dict[str, dict[str, Any]]:
        if self._force_override:
            return self._threshold_cache["__override__"]
        return load_profile_thresholds(
            profile_id,
            profiles_root=self._profiles_root,
            cache=self._threshold_cache,
        )


# ── Method 1: thresholds ─────────────────────────────────────────────


def _threshold_check(
    readings: list[dict[str, Any]],
    thresholds: dict[str, dict[str, Any]],
    history: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Compare each live reading against its profile's warning/critical bands."""
    if not readings or not thresholds:
        return []
    by_pid, by_name = _index_thresholds(thresholds)
    anomalies: list[dict[str, Any]] = []
    for reading in readings:
        entry = _find_threshold_entry(reading, by_pid, by_name)
        if entry is None:
            continue
        try:
            value = float(reading.get("value"))
        except (TypeError, ValueError):
            continue
        anomaly = _evaluate_threshold(reading, value, entry)
        if anomaly is not None:
            anomaly["trend"] = _trend_for_reading(history or [], reading)
            anomalies.append(anomaly)
    return anomalies


def _index_thresholds(
    thresholds: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_pid: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    for name, entry in thresholds.items():
        if not isinstance(entry, dict):
            continue
        merged = {**entry, "_threshold_key": name}
        by_name[name.lower()] = merged
        pid = entry.get("pid")
        if pid:
            by_pid[str(pid).upper()] = merged
    return by_pid, by_name


def _find_threshold_entry(
    reading: dict[str, Any],
    by_pid: dict[str, dict[str, Any]],
    by_name: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    pid = reading.get("pid")
    if pid:
        entry = by_pid.get(str(pid).upper())
        if entry is not None:
            return entry
    name = reading.get("name")
    if name:
        return by_name.get(str(name).lower())
    return None


def _evaluate_threshold(
    reading: dict[str, Any],
    value: float,
    entry: dict[str, Any],
) -> dict[str, Any] | None:
    """Return one anomaly dict, or None if the reading is in band.

    Severity ladder per task spec: critical > warning. Critical wins when
    both bounds are crossed.
    """
    crit_high = _as_float(entry.get("critical_high"))
    crit_low = _as_float(entry.get("critical_low"))
    warn_high = _as_float(entry.get("warning_high"))
    warn_low = _as_float(entry.get("warning_low"))
    pid_label = str(reading.get("pid") or entry.get("pid") or "?")
    name = entry.get("name") or reading.get("name") or entry.get("_threshold_key")
    unit = reading.get("unit") or entry.get("unit") or ""

    if crit_high is not None and value > crit_high:
        return _threshold_anomaly(
            pid_label, name, value, crit_high, "critical", "above_critical_high", unit
        )
    if crit_low is not None and value < crit_low:
        return _threshold_anomaly(
            pid_label, name, value, crit_low, "critical", "below_critical_low", unit
        )
    if warn_high is not None and value > warn_high:
        return _threshold_anomaly(
            pid_label, name, value, warn_high, "high", "above_warning_high", unit
        )
    if warn_low is not None and value < warn_low:
        return _threshold_anomaly(
            pid_label, name, value, warn_low, "high", "below_warning_low", unit
        )
    return None


def _threshold_anomaly(
    pid: str,
    name: str | None,
    value: float,
    threshold: float,
    severity: str,
    band: str,
    unit: str,
) -> dict[str, Any]:
    return {
        "pid": pid,
        "name": name,
        "type": "threshold",
        "method": "threshold",
        "severity": severity,
        "value": value,
        "threshold": threshold,
        "band": band,
        "unit": unit,
        "description": (
            f"{name or pid} = {value} {unit} crossed {band} ({threshold})".strip()
        ),
        "timestamp": _detection_timestamp(),
    }


# ── Method 2: z-score ────────────────────────────────────────────────


def _zscore_check(
    readings: list[dict[str, Any]],
    history: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Flag any current reading whose z-score over the last 100 samples > 3."""
    if not readings:
        return []
    history_by_pid = _group_history_by_pid(history)
    anomalies: list[dict[str, Any]] = []
    for reading in readings:
        key = _reading_key(reading)
        if key is None:
            continue
        samples = history_by_pid.get(key)
        if samples is None or len(samples) < Z_SCORE_WINDOW:
            continue
        window = samples[-Z_SCORE_WINDOW:]
        try:
            value = float(reading.get("value"))
        except (TypeError, ValueError):
            continue
        mean, std = _mean_std(window)
        if std == 0.0 or math.isnan(std):
            continue
        z = (value - mean) / std
        if abs(z) > Z_SCORE_THRESHOLD:
            trend = _trend_from_values(samples[-10:])
            anomalies.append(
                {
                    "pid": str(reading.get("pid") or key),
                    "name": reading.get("name"),
                    "type": "z_score",
                    "method": "zscore",
                    "severity": "high" if abs(z) <= 5.0 else "critical",
                    "value": value,
                    "z_score": float(z),
                    "mean": float(mean),
                    "std": float(std),
                    "expected_range": (
                        float(mean - Z_SCORE_THRESHOLD * std),
                        float(mean + Z_SCORE_THRESHOLD * std),
                    ),
                    "score": float(abs(z)),
                    "trend": trend,
                    "timestamp": _detection_timestamp(),
                    "description": (
                        f"{reading.get('name') or key} z={z:.2f} "
                        f"(μ={mean:.2f}, σ={std:.2f})"
                    ),
                }
            )
    return anomalies


def _group_history_by_pid(history: list[dict[str, Any]]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for r in history:
        key = _reading_key(r)
        if key is None:
            continue
        try:
            v = float(r.get("value"))
        except (TypeError, ValueError):
            continue
        out.setdefault(key, []).append(v)
    return out


def _trend_for_reading(
    history: list[dict[str, Any]],
    reading: dict[str, Any],
) -> str:
    key = _reading_key(reading)
    if key is None:
        return "unknown"
    samples: list[tuple[float, float]] = []
    for item in history:
        if _reading_key(item) != key:
            continue
        try:
            ts = float(item.get("timestamp", len(samples)))
            value = float(item.get("value"))
        except (TypeError, ValueError):
            continue
        samples.append((ts, value))
    values = [value for _, value in sorted(samples, key=lambda sample: sample[0])[-10:]]
    return _trend_from_values(values)


def _trend_from_values(values: list[float]) -> str:
    if len(values) < 3:
        return "unknown"
    a, b, c = values[-3:]
    if a < b < c:
        return "rising"
    if a > b > c:
        return "falling"
    return "stable"


def _reading_key(reading: dict[str, Any]) -> str | None:
    pid = reading.get("pid")
    if pid:
        return str(pid).upper()
    name = reading.get("name")
    return str(name).lower() if name else None


def _mean_std(samples: list[float]) -> tuple[float, float]:
    n = len(samples)
    if n == 0:
        return 0.0, 0.0
    mean = sum(samples) / n
    if n < 2:
        return mean, 0.0
    var = sum((x - mean) ** 2 for x in samples) / (n - 1)  # ddof=1
    return mean, math.sqrt(var)


# ── Method 3: Isolation Forest ───────────────────────────────────────


def _isolation_forest_check(
    readings: list[dict[str, Any]],
    history: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str | None]:
    """Multivariate outlier detection. Skips silently on any error."""
    total_rows = len(history)
    if total_rows < IFOREST_MIN_SAMPLES:
        reason = (
            f"IsolationForest skipped: only {total_rows} history samples "
            f"({IFOREST_MIN_SAMPLES} required)"
        )
        logger.info(reason)
        return [], reason

    try:
        import numpy as np
        from pyod.models.iforest import IForest
    except ImportError as exc:
        logger.info("isolation forest skipped — pyod not available: %s", exc)
        return [], f"IsolationForest skipped: pyod not available ({exc})"

    matrix, pid_order = _pivot_history_to_matrix(history)
    if matrix.shape[0] < IFOREST_MIN_SAMPLES or matrix.shape[1] == 0:
        reason = _iforest_incomplete_history_reason(
            history,
            complete_rows=int(matrix.shape[0]),
            total_rows=total_rows,
            required=IFOREST_MIN_SAMPLES,
        )
        logger.info(reason)
        return [], reason

    current_vec = _current_vector(readings, pid_order, matrix)
    if current_vec is None:
        reason = "IsolationForest skipped: no current readings matched training PIDs"
        logger.info(reason)
        return [], reason

    try:
        clf = IForest(
            contamination=IFOREST_CONTAMINATION,
            random_state=IFOREST_RANDOM_STATE,
        )
        clf.fit(matrix)
        sample = current_vec.reshape(1, -1)
        label = int(clf.predict(sample)[0])
        score = float(clf.decision_function(sample)[0])
    except Exception as exc:  # noqa: BLE001
        logger.warning("isolation forest fit/predict failed: %s", exc)
        return [], f"IsolationForest skipped: fit/predict failed ({exc})"

    if label != 1:
        return [], None

    return (
        [
            {
                "pid": "multivariate",
                "name": "multivariate_outlier",
                "type": "isolation_forest",
                "method": "isolation_forest",
                "severity": "high",
                "anomaly_score": score,
                "score": score,
                "contamination": IFOREST_CONTAMINATION,
                "n_samples": int(matrix.shape[0]),
                "n_features": int(matrix.shape[1]),
                "feature_pids": list(pid_order),
                "trend": "unknown",
                "timestamp": _detection_timestamp(),
                "description": (
                    f"multivariate outlier across {matrix.shape[1]} PIDs "
                    f"(score={score:.3f})"
                ),
            }
        ],
        None,
    )


def _iforest_incomplete_history_reason(
    history: list[dict[str, Any]],
    *,
    complete_rows: int,
    total_rows: int,
    required: int,
) -> str:
    by_ts: dict[float, set[str]] = {}
    pids_seen: set[str] = set()
    for reading in history:
        ts = reading.get("timestamp")
        key = _reading_key(reading)
        if ts is None or key is None:
            continue
        by_ts.setdefault(float(ts), set()).add(key)
        pids_seen.add(key)

    missing_by_pid: dict[str, int] = {pid: 0 for pid in pids_seen}
    for row in by_ts.values():
        for pid in pids_seen - row:
            missing_by_pid[pid] += 1
    pids_with_gaps = sorted(pid for pid, count in missing_by_pid.items() if count > 0)
    missing_pids = len(pids_with_gaps)
    return (
        f"IsolationForest skipped: {complete_rows} complete rows out of "
        f"{total_rows} total ({required} required). {missing_pids} PIDs have gaps: "
        f"{pids_with_gaps}"
    )


def _pivot_history_to_matrix(history: list[dict[str, Any]]) -> tuple[Any, list[str]]:
    """Group history by timestamp into a wide (n_rows, n_features) matrix.

    Only timestamps with values for every PID are kept — IsolationForest
    cannot consume NaNs and we'd rather drop than impute silently.
    """
    import numpy as np

    by_ts: dict[float, dict[str, float]] = {}
    pids_seen: set[str] = set()
    for r in history:
        ts = r.get("timestamp")
        key = _reading_key(r)
        if ts is None or key is None:
            continue
        try:
            v = float(r.get("value"))
        except (TypeError, ValueError):
            continue
        by_ts.setdefault(float(ts), {})[key] = v
        pids_seen.add(key)
    if not pids_seen:
        return np.empty((0, 0)), []
    pid_order = sorted(pids_seen)
    rows: list[list[float]] = []
    for ts in sorted(by_ts.keys()):
        row_dict = by_ts[ts]
        if all(p in row_dict for p in pid_order):
            rows.append([row_dict[p] for p in pid_order])
    if not rows:
        return np.empty((0, len(pid_order))), pid_order
    return np.asarray(rows, dtype=float), pid_order


def _current_vector(
    readings: list[dict[str, Any]],
    pid_order: list[str],
    matrix: Any,
) -> Any | None:
    """Build the live observation vector aligned to the training column order.

    Missing PIDs fall back to the training-set column mean so the model
    sees a centered placeholder instead of refusing to score.
    """
    import numpy as np

    if not pid_order:
        return None
    current: dict[str, float] = {}
    for r in readings:
        key = _reading_key(r)
        if key is None:
            continue
        try:
            current[key] = float(r.get("value"))
        except (TypeError, ValueError):
            continue
    if not any(p in current for p in pid_order):
        return None
    means = matrix.mean(axis=0)
    out = np.empty(len(pid_order), dtype=float)
    for i, p in enumerate(pid_order):
        out[i] = current.get(p, float(means[i]))
    return out


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
