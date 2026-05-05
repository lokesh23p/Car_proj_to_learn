import test from "node:test";
import assert from "node:assert/strict";

import { computeStepWindow } from "./workflowPanelLayout.ts";

test("computeStepWindow shows all steps when they fit the rail", () => {
  assert.deepEqual(computeStepWindow(4, 2), {
    start: 1,
    end: 4,
    hiddenAbove: 0,
    hiddenBelow: 0,
  });
});

test("computeStepWindow centers a five-step window on the active step", () => {
  assert.deepEqual(computeStepWindow(10, 6), {
    start: 4,
    end: 8,
    hiddenAbove: 3,
    hiddenBelow: 2,
  });
});

test("computeStepWindow clamps the window at the first and last step", () => {
  assert.deepEqual(computeStepWindow(10, 1), {
    start: 1,
    end: 5,
    hiddenAbove: 0,
    hiddenBelow: 5,
  });
  assert.deepEqual(computeStepWindow(10, 10), {
    start: 6,
    end: 10,
    hiddenAbove: 5,
    hiddenBelow: 0,
  });
});
