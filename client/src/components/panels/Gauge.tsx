"use client";

import type { PidHistoryPoint } from "@/store/telemetryStore";
import { surfaceTokens, statusTokens } from "@/styles/tokens";
import {
  gaugeRangePercent,
  gaugeStatus,
  gaugeStatusColor,
  type GaugeStatus,
  type PidDef,
} from "./gaugeMetrics";

// ── Public types ─────────────────────────────────────────────────────────────

export type { GaugeStatus, PidDef } from "./gaugeMetrics";

export interface GaugeProps {
  def: PidDef;
  value: number | null;
  history: PidHistoryPoint[];
  isAnomalous: boolean;
}

// ── Color maps ───────────────────────────────────────────────────────────────

const STATUS_VALUE_COLOR: Record<GaugeStatus, string> = {
  normal: "text-brand-text",
  warning: "text-brand-warning",
  critical: "text-brand-critical",
  idle: "text-brand-muted",
};

// ── Gauge component ──────────────────────────────────────────────────────────

export function Gauge({ def, value, isAnomalous }: GaugeProps) {
  const status = gaugeStatus(value, def);
  const decimals = def.decimals ?? 1;
  const displayValue =
    value === null ? "—" : value.toFixed(decimals);
  const valueColor = STATUS_VALUE_COLOR[status];
  const barColor = gaugeStatusColor(status);
  const barPercent = gaugeRangePercent(value, def);
  const isAlert = isAnomalous && status !== "normal" && status !== "idle";

  return (
    <div
      className={`relative flex h-28 w-32 flex-none flex-col justify-between rounded-lg border px-3 py-2.5 ${
        isAlert && status === "critical"
          ? "animate-pulse shadow-[0_0_12px_2px_rgba(255,46,46,0.25)]"
          : ""
      }`}
      style={{
        backgroundColor: surfaceTokens.elevated,
        borderColor: surfaceTokens.overlay,
      }}
    >
      {/* PID name */}
      <p className="truncate text-[10px] font-semibold uppercase text-brand-muted">
        {def.name}
      </p>

      {/* Value + unit */}
      <div className="flex min-w-0 items-baseline gap-1.5">
        <span className={`font-mono text-3xl font-bold tabular-nums leading-none ${valueColor}`}>
          {displayValue}
        </span>
        <span className="truncate text-xs font-medium text-brand-muted/75">{def.unit}</span>
      </div>

      {/* Anomaly badge */}
      {isAlert && (
        <span
          className="absolute right-2.5 top-2.5 h-1.5 w-1.5 rounded-full"
          style={{
            backgroundColor: status === "critical" ? statusTokens.critical : statusTokens.warning,
          }}
        />
      )}

      {/* Range status bar */}
      <div className="h-1.5 w-full overflow-hidden rounded-full" style={{ backgroundColor: surfaceTokens.overlay }}>
        <div
          className="h-full rounded-full transition-all duration-300"
          style={{ width: `${barPercent}%`, backgroundColor: barColor }}
        />
      </div>
    </div>
  );
}
