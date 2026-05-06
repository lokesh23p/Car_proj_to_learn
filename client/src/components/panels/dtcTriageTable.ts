import type { DetectedDTC } from "../../store/sessionStore";

export type DtcSeverityTone = "critical" | "warning" | "info" | "muted";

const TRIAGE_RANK: Record<DetectedDTC["severity"], number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
};

const SYSTEM_RANK: Record<string, number> = {
  P: 0, // Powertrain / engine-drive critical path
  C: 1, // Chassis
  U: 2, // Network / comms
  B: 3, // Body / peripherals
};

const PERIPHERAL_HINTS = /(horn|audio|speaker|lamp|light|window|mirror|wiper|infotainment|seat|door)/i;

function systemPriority(dtc: DetectedDTC): number {
  const prefix = dtc.code[0]?.toUpperCase() ?? "";
  let rank = SYSTEM_RANK[prefix] ?? 4;
  if (PERIPHERAL_HINTS.test(dtc.description)) rank += 2;
  return rank;
}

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
    const systemDelta = systemPriority(a) - systemPriority(b);
    if (systemDelta !== 0) return systemDelta;
    return a.code.localeCompare(b.code);
  });
}

export function groupDtcsBySeverity(dtcs: DetectedDTC[]): Array<{
  severity: DetectedDTC["severity"];
  items: DetectedDTC[];
}> {
  const ordered = sortDtcsForTriage(dtcs);
  const severityOrder: DetectedDTC["severity"][] = ["critical", "high", "medium", "low"];
  return severityOrder
    .map((severity) => ({
      severity,
      items: ordered.filter((row) => row.severity === severity),
    }))
    .filter((group) => group.items.length > 0);
}

export function dtcTriageBreakdownLabel(dtcs: DetectedDTC[]): string {
  const critical = dtcs.filter((dtc) => dtc.severity === "critical").length;
  const warning = dtcs.filter(
    (dtc) => dtc.severity === "high" || dtc.severity === "medium",
  ).length;

  return `${critical} Critical · ${warning} Warning`;
}
