import test from "node:test";
import assert from "node:assert/strict";

import { visibleRulEstimates, rulSeverityForHealth } from "./rulOverlay.ts";

test("visibleRulEstimates hides estimates below confidence floor", () => {
  const estimates = visibleRulEstimates([
    {
      partUid: "PWR.ELEC.BATTERY",
      component: "Battery",
      subsystem: "electrical",
      healthScore: 0.82,
      rulHours: 420,
      confidence: 0.86,
      degradationTrend: "stable",
      nextServiceRecommendation: "Monitor charging voltage",
      model: "heuristic_weibull_proxy",
    },
    {
      partUid: "PWR.EXH.CAT",
      component: "Catalytic Converter",
      subsystem: "exhaust",
      healthScore: 1,
      rulHours: 0,
      confidence: 0.42,
      degradationTrend: "insufficient_data",
      nextServiceRecommendation: "More data required",
      model: "heuristic_weibull_proxy",
    },
  ]);

  assert.deepEqual(estimates.map((e) => e.partUid), ["PWR.ELEC.BATTERY"]);
});

test("rulSeverityForHealth maps health scores to scene severities", () => {
  assert.equal(rulSeverityForHealth(0.85), "info");
  assert.equal(rulSeverityForHealth(0.55), "warning");
  assert.equal(rulSeverityForHealth(0.25), "critical");
});
