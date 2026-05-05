import test from "node:test";
import assert from "node:assert/strict";

import {
  gaugeRangePercent,
  gaugeStatusColor,
  mostCriticalReadingSummary,
  type PidDef,
} from "./gaugeMetrics.ts";
import { statusTokens } from "../../styles/tokens.ts";

const rpm: PidDef = {
  pid: "RPM",
  name: "Engine RPM",
  unit: "rpm",
  min: 0,
  max: 8000,
  warningMax: 5500,
  criticalMax: 6500,
  decimals: 0,
};

test("gaugeRangePercent maps values into the PID min/max range", () => {
  assert.equal(gaugeRangePercent(null, rpm), 0);
  assert.equal(gaugeRangePercent(4000, rpm), 50);
  assert.equal(gaugeRangePercent(-100, rpm), 0);
  assert.equal(gaugeRangePercent(9000, rpm), 100);
});

test("gaugeStatusColor uses semantic status tokens", () => {
  assert.equal(gaugeStatusColor("normal"), statusTokens.ok);
  assert.equal(gaugeStatusColor("warning"), statusTokens.warning);
  assert.equal(gaugeStatusColor("critical"), statusTokens.critical);
  assert.equal(gaugeStatusColor("idle"), statusTokens.info);
});

test("mostCriticalReadingSummary selects the highest severity live reading", () => {
  const coolant: PidDef = {
    pid: "COOLANT_TEMP",
    name: "Coolant Temp",
    unit: "°C",
    min: 60,
    max: 135,
    warningMax: 100,
    criticalMax: 110,
    decimals: 1,
  };
  const battery: PidDef = {
    pid: "BATTERY",
    name: "Battery V",
    unit: "V",
    min: 10,
    max: 16,
    warningMin: 12,
    criticalMin: 11.5,
    decimals: 2,
  };

  assert.deepEqual(
    mostCriticalReadingSummary(
      [rpm, coolant, battery],
      new Map([
        ["RPM", 3200],
        ["COOLANT_TEMP", 104.2],
        ["BATTERY", 11.2],
      ]),
    ),
    {
      label: "Battery V",
      value: "11.20",
      unit: "V",
      status: "critical",
    },
  );
});

test("mostCriticalReadingSummary returns null without live readings", () => {
  assert.equal(mostCriticalReadingSummary([rpm], new Map()), null);
});
