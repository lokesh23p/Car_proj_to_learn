import { statusTokens } from "../../styles/tokens.ts";

export interface PidDef {
  pid: string;
  name: string;
  unit: string;
  min: number;
  max: number;
  warningMax?: number;
  criticalMax?: number;
  warningMin?: number;
  criticalMin?: number;
  /** Decimal places to show on the value. Default 1. */
  decimals?: number;
}

export type GaugeStatus = "normal" | "warning" | "critical" | "idle";

export function gaugeStatus(value: number | null, def: PidDef): GaugeStatus {
  if (value === null) return "idle";
  if (
    (def.criticalMax !== undefined && value > def.criticalMax) ||
    (def.criticalMin !== undefined && value < def.criticalMin)
  )
    return "critical";
  if (
    (def.warningMax !== undefined && value > def.warningMax) ||
    (def.warningMin !== undefined && value < def.warningMin)
  )
    return "warning";
  return "normal";
}

export function gaugeRangePercent(value: number | null, def: PidDef): number {
  if (value === null) return 0;
  const range = def.max - def.min || 1;
  const raw = ((value - def.min) / range) * 100;
  return Math.max(0, Math.min(100, Math.round(raw)));
}

export function gaugeStatusColor(status: GaugeStatus): string {
  if (status === "critical") return statusTokens.critical;
  if (status === "warning") return statusTokens.warning;
  if (status === "idle") return statusTokens.info;
  return statusTokens.ok;
}

export interface ReadingSummary {
  label: string;
  value: string;
  unit: string;
  status: GaugeStatus;
}

const STATUS_RANK: Record<GaugeStatus, number> = {
  critical: 3,
  warning: 2,
  normal: 1,
  idle: 0,
};

export function mostCriticalReadingSummary(
  defs: PidDef[],
  readings: Map<string, number>,
): ReadingSummary | null {
  let selected: ReadingSummary | null = null;

  for (const def of defs) {
    const value = readings.get(def.pid);
    if (value === undefined) continue;

    const status = gaugeStatus(value, def);
    const summary: ReadingSummary = {
      label: def.name,
      value: value.toFixed(def.decimals ?? 1),
      unit: def.unit,
      status,
    };

    if (!selected || STATUS_RANK[summary.status] > STATUS_RANK[selected.status]) {
      selected = summary;
    }
  }

  return selected;
}
