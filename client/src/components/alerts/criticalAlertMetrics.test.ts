import test from "node:test";
import assert from "node:assert/strict";

import {
  criticalAlertText,
  criticalAlertRecommendation,
  visibleCriticalAlerts,
  shouldBlockWorkflowNext,
  type CriticalAlertView,
} from "./criticalAlertMetrics.ts";

const alert = (overrides: Partial<CriticalAlertView> = {}): CriticalAlertView => ({
  id: "COOLANT_TEMP",
  pid: "COOLANT_TEMP",
  sensorName: "Coolant Temp",
  value: 108,
  unit: "°C",
  limit: 100,
  band: "above_critical_high",
  timestamp: 1_700_000_000,
  ...overrides,
});

test("criticalAlertText formats sensor value and critical limit", () => {
  assert.equal(
    criticalAlertText(alert()),
    "COOLANT TEMP is 108°C — exceeds critical threshold of 100°C",
  );
});

test("criticalAlertRecommendation uses sensor-specific immediate action", () => {
  assert.equal(
    criticalAlertRecommendation(alert()),
    "Stop engine immediately and allow to cool",
  );
  assert.equal(
    criticalAlertRecommendation(alert({ sensorName: "Battery Voltage", pid: "BATTERY" })),
    "Reduce electrical load and inspect charging system",
  );
});

test("visibleCriticalAlerts caps the visible stack and reports overflow", () => {
  const alerts = [
    alert({ id: "a", timestamp: 1 }),
    alert({ id: "b", timestamp: 4 }),
    alert({ id: "c", timestamp: 2 }),
    alert({ id: "d", timestamp: 3 }),
  ];

  const result = visibleCriticalAlerts(alerts, new Set(["c"]));

  assert.deepEqual(result.visible.map((item) => item.id), ["b", "d", "a"]);
  assert.equal(result.moreCount, 0);
});

test("visibleCriticalAlerts reports hidden active alerts after three visible", () => {
  const result = visibleCriticalAlerts(
    [
      alert({ id: "a", timestamp: 1 }),
      alert({ id: "b", timestamp: 2 }),
      alert({ id: "c", timestamp: 3 }),
      alert({ id: "d", timestamp: 4 }),
    ],
    new Set(),
  );

  assert.deepEqual(result.visible.map((item) => item.id), ["d", "c", "b"]);
  assert.equal(result.moreCount, 1);
});

test("shouldBlockWorkflowNext only blocks active workflows with visible critical alerts", () => {
  assert.equal(shouldBlockWorkflowNext(true, [alert()]), true);
  assert.equal(shouldBlockWorkflowNext(false, [alert()]), false);
  assert.equal(shouldBlockWorkflowNext(true, []), false);
});

test("visibleCriticalAlerts shows all alerts when expanded", () => {
  const result = visibleCriticalAlerts(
    [
      alert({ id: "a", timestamp: 1 }),
      alert({ id: "b", timestamp: 2 }),
      alert({ id: "c", timestamp: 3 }),
      alert({ id: "d", timestamp: 4 }),
    ],
    new Set(),
    true,
  );

  assert.deepEqual(result.visible.map((item) => item.id), ["d", "c", "b", "a"]);
  assert.equal(result.moreCount, 0);
});

test("criticalAlertRecommendation stops engine for oil pressure loss", () => {
  assert.equal(
    criticalAlertRecommendation(alert({ pid: "OIL_PRESSURE", sensorName: "Oil Pressure" })),
    "Stop engine immediately — critical oil pressure loss",
  );
});

test("criticalAlertRecommendation does not trigger engine stop for intake air temperature", () => {
  const rec = criticalAlertRecommendation(
    alert({ pid: "IAT", sensorName: "Intake Air Temp" }),
  );
  assert.notEqual(rec, "Stop engine immediately and allow to cool");
});

test("criticalAlertRecommendation suggests air system inspection for MAF sensor", () => {
  assert.equal(
    criticalAlertRecommendation(alert({ pid: "MAF", sensorName: "Mass Air Flow" })),
    "Inspect air filter and intake system",
  );
});
