import test from "node:test";
import assert from "node:assert/strict";

import {
  dtcSeverityTone,
  dtcTriageBreakdownLabel,
  sortDtcsForTriage,
} from "./dtcTriageTable.ts";
import type { DetectedDTC } from "../../store/sessionStore.ts";

function dtc(
  code: string,
  severity: DetectedDTC["severity"],
  status: DetectedDTC["status"] = "pending",
): DetectedDTC {
  return {
    code,
    description: `${code} description`,
    severity,
    status,
    affectedPartUids: [],
  };
}

test("sortDtcsForTriage orders critical faults before warnings, medium, and stored info", () => {
  const rows = [
    dtc("P0400", "low", "stored"),
    dtc("P0300", "medium"),
    dtc("P0200", "high"),
    dtc("P0100", "critical"),
    dtc("P0500", "low", "pending"),
  ];

  assert.deepEqual(
    sortDtcsForTriage(rows).map((row) => row.code),
    ["P0100", "P0200", "P0300", "P0500", "P0400"],
  );
  assert.deepEqual(
    rows.map((row) => row.code),
    ["P0400", "P0300", "P0200", "P0100", "P0500"],
  );
});

test("sortDtcsForTriage prioritizes engine/powertrain codes within same severity", () => {
  const rows = [
    dtc("B2000", "high"),
    dtc("P0101", "high"),
    dtc("C1000", "high"),
  ];

  assert.deepEqual(
    sortDtcsForTriage(rows).map((row) => row.code),
    ["P0101", "C1000", "B2000"],
  );
});

test("dtcTriageBreakdownLabel groups critical and warning counts for the header", () => {
  assert.equal(
    dtcTriageBreakdownLabel([
      dtc("P0100", "critical"),
      dtc("P0200", "high"),
      dtc("P0300", "medium"),
      dtc("P0400", "low", "stored"),
    ]),
    "1 Critical · 2 Warning",
  );
});

test("dtcTriageBreakdownLabel includes stored faults visible in the panel", () => {
  assert.equal(
    dtcTriageBreakdownLabel([
      dtc("P0230", "high", "stored"),
      dtc("P0520", "high", "stored"),
      dtc("P0101", "medium", "stored"),
    ]),
    "0 Critical · 3 Warning",
  );
});

test("dtcSeverityTone maps row edge colors to semantic status tones", () => {
  assert.equal(dtcSeverityTone(dtc("P0100", "critical")), "critical");
  assert.equal(dtcSeverityTone(dtc("P0200", "high")), "critical");
  assert.equal(dtcSeverityTone(dtc("P0300", "medium")), "warning");
  assert.equal(dtcSeverityTone(dtc("P0400", "low", "pending")), "info");
  assert.equal(dtcSeverityTone(dtc("P0500", "low", "stored")), "muted");
});
