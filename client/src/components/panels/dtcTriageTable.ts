import type { DetectedDTC } from "../../store/sessionStore";

export type DtcSeverityTone = "critical" | "warning" | "info" | "muted";

const TRIAGE_RANK: Record<DetectedDTC["severity"], number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
};

export function dtcSeverityTone(dtc: DetectedDTC): DtcSeverityTone {
  if (dtc.status === "stored") return "muted";
  if (dtc.severity === "critical" || dtc.severity === "high") return "critical";
  if (dtc.severity === "medium") return "warning";
  return "info";
}

export function sortDtcsForTriage(dtcs: DetectedDTC[]): DetectedDTC[] {
  return [...dtcs].sort((a, b) => {
    const statusDelta = Number(a.status === "stored") - Number(b.status === "stored");
    if (statusDelta !== 0) return statusDelta;
    const severityDelta = TRIAGE_RANK[a.severity] - TRIAGE_RANK[b.severity];
    if (severityDelta !== 0) return severityDelta;
    return a.code.localeCompare(b.code);
  });
}

export function dtcTriageBreakdownLabel(dtcs: DetectedDTC[]): string {
  const critical = dtcs.filter((dtc) => dtc.severity === "critical").length;
  const warning = dtcs.filter(
    (dtc) => dtc.severity === "high" || dtc.severity === "medium",
  ).length;

  return `${critical} Critical · ${warning} Warning`;
}
