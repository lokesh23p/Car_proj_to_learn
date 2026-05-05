import test from "node:test";
import assert from "node:assert/strict";

import { shouldAutoRotateIdleScene } from "./idleAutoRotate.ts";

test("shouldAutoRotateIdleScene rotates only before interaction while scene is idle", () => {
  assert.equal(
    shouldAutoRotateIdleScene({
      selectedPartUid: null,
      scanProgress: null,
      isWorkflowActive: false,
      focusTargetActive: false,
      userHasInteracted: false,
    }),
    true,
  );
});

test("shouldAutoRotateIdleScene pauses after user interaction", () => {
  assert.equal(
    shouldAutoRotateIdleScene({
      selectedPartUid: null,
      scanProgress: null,
      isWorkflowActive: false,
      focusTargetActive: false,
      userHasInteracted: true,
    }),
    false,
  );
});

test("shouldAutoRotateIdleScene pauses when a part is selected or scan/workflow is active", () => {
  assert.equal(
    shouldAutoRotateIdleScene({
      selectedPartUid: "PWR.ENGINE",
      scanProgress: null,
      isWorkflowActive: false,
      focusTargetActive: false,
      userHasInteracted: false,
    }),
    false,
  );
  assert.equal(
    shouldAutoRotateIdleScene({
      selectedPartUid: null,
      scanProgress: "Scanning ECUs...",
      isWorkflowActive: false,
      focusTargetActive: false,
      userHasInteracted: false,
    }),
    false,
  );
  assert.equal(
    shouldAutoRotateIdleScene({
      selectedPartUid: null,
      scanProgress: null,
      isWorkflowActive: true,
      focusTargetActive: false,
      userHasInteracted: false,
    }),
    false,
  );
});

test("shouldAutoRotateIdleScene pauses while a camera focus target is active", () => {
  assert.equal(
    shouldAutoRotateIdleScene({
      selectedPartUid: null,
      scanProgress: null,
      isWorkflowActive: false,
      focusTargetActive: true,
      userHasInteracted: false,
    }),
    false,
  );
});
