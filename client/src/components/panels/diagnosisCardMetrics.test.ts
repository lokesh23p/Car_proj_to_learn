import test from "node:test";
import assert from "node:assert/strict";

import {
  diagnosisEvidenceView,
  diagnosisSeverityDisplay,
  visibleDiagnosisEvidence,
} from "./diagnosisCardMetrics.ts";
import { statusTokens } from "../../styles/tokens.ts";

test("diagnosisSeverityDisplay maps DTC severity to semantic labels and colors", () => {
  assert.deepEqual(diagnosisSeverityDisplay("critical"), {
    label: "Critical",
    color: statusTokens.critical,
  });
  assert.deepEqual(diagnosisSeverityDisplay("high"), {
    label: "Warning",
    color: statusTokens.warning,
  });
  assert.deepEqual(diagnosisSeverityDisplay("medium"), {
    label: "Warning",
    color: statusTokens.warning,
  });
  assert.deepEqual(diagnosisSeverityDisplay("low"), {
    label: "Info",
    color: statusTokens.info,
  });
});

test("diagnosisEvidenceView classifies DTC evidence with severity metadata", () => {
  assert.deepEqual(diagnosisEvidenceView("P0520 [critical]"), {
    type: "dtc",
    text: "P0520 [critical]",
    code: "P0520",
    severity: "critical",
  });
});

test("diagnosisEvidenceView classifies sensor evidence from readings", () => {
  assert.deepEqual(diagnosisEvidenceView("control_module_voltage = 12.428V"), {
    type: "sensor",
    text: "control_module_voltage = 12.428V",
  });
});

test("diagnosisEvidenceView treats narrative evidence as text", () => {
  assert.deepEqual(diagnosisEvidenceView("symptom pattern matches low oil pressure"), {
    type: "text",
    text: "symptom pattern matches low oil pressure",
  });
});

test("visibleDiagnosisEvidence limits collapsed evidence to three items", () => {
  assert.deepEqual(
    visibleDiagnosisEvidence(["a", "b", "c", "d", "e"], false),
    { items: ["a", "b", "c"], hiddenCount: 2 },
  );
  assert.deepEqual(
    visibleDiagnosisEvidence(["a", "b", "c", "d", "e"], true),
    { items: ["a", "b", "c", "d", "e"], hiddenCount: 0 },
  );
});
