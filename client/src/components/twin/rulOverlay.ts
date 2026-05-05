import type { HighlightSeverity } from "../../store/sceneStore";
import type { RulEstimate } from "../../store/telemetryStore";

export const RUL_VISIBLE_CONFIDENCE_FLOOR = 0.60;

export function visibleRulEstimates(estimates: RulEstimate[]): RulEstimate[] {
  return estimates.filter((estimate) => estimate.confidence >= RUL_VISIBLE_CONFIDENCE_FLOOR);
}

export function rulSeverityForHealth(healthScore: number): HighlightSeverity {
  if (healthScore < 0.35) return "critical";
  if (healthScore < 0.75) return "warning";
  return "info";
}

export function healthColorForScore(healthScore: number): string {
  if (healthScore < 0.35) return "#ef4444";
  if (healthScore < 0.75) return "#f59e0b";
  return "#22c55e";
}
