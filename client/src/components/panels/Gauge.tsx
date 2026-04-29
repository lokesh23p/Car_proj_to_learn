"use client";

import { useMemo } from "react";
import type { PidHistoryPoint } from "@/store/telemetryStore";

// ── Public types ─────────────────────────────────────────────────────────────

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

export interface GaugeProps {
  def: PidDef;
  value: number | null;
  history: PidHistoryPoint[];
  isAnomalous: boolean;
}

// ── Status helper ────────────────────────────────────────────────────────────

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

// ── Color maps ───────────────────────────────────────────────────────────────

const STATUS_VALUE_COLOR: Record<GaugeStatus, string> = {
  normal:   "text-brand-lime",
  warning:  "text-brand-warning",
  critical: "text-brand-critical",
  idle:     "text-brand-muted",
};

const STATUS_SPARK_COLOR: Record<GaugeStatus, string> = {
  normal:   "#39FF14",
  warning:  "#FF4500",
  critical: "#FF2E2E",
  idle:     "#606060",
};

const STATUS_RING_COLOR: Record<GaugeStatus, string> = {
  normal:   "border-brand-lime/20",
  warning:  "border-brand-warning/30",
  critical: "border-brand-critical/40",
  idle:     "border-brand-border",
};

// ── SVG sparkline ────────────────────────────────────────────────────────────

const SPARK_W = 120;
const SPARK_H = 28;

function buildSparkPath(
  history: PidHistoryPoint[],
  min: number,
  max: number,
): string {
  if (history.length < 2) return "";
  const range = max - min || 1;
  const xStep = SPARK_W / (history.length - 1);
  const points = history.map((pt, i) => {
    const x = i * xStep;
    const y = SPARK_H - ((pt.v - min) / range) * SPARK_H;
    return `${x.toFixed(1)},${Math.max(1, Math.min(SPARK_H - 1, y)).toFixed(1)}`;
  });
  return `M ${points.join(" L ")}`;
}

// ── Gauge component ──────────────────────────────────────────────────────────

export function Gauge({ def, value, history, isAnomalous }: GaugeProps) {
  const status = gaugeStatus(value, def);
  const decimals = def.decimals ?? 1;
  const displayValue =
    value === null ? "—" : value.toFixed(decimals);

  // Take the last 60 samples for the sparkline (30 s at 0.5 s)
  const sparkHistory = history.slice(-60);

  const sparkPath = useMemo(
    () => buildSparkPath(sparkHistory, def.min, def.max),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [sparkHistory.length > 0 ? sparkHistory[sparkHistory.length - 1].v : 0, def.min, def.max],
  );

  const sparkColor = STATUS_SPARK_COLOR[status];
  const valueColor = STATUS_VALUE_COLOR[status];
  const ringColor  = STATUS_RING_COLOR[status];

  return (
    <div
      className={`relative flex flex-col justify-between rounded-xl border bg-brand-surface/80 p-2.5 ${ringColor} ${
        isAnomalous && status === "critical"
          ? "animate-pulse shadow-[0_0_12px_2px_rgba(255,46,46,0.25)]"
          : ""
      }`}
    >
      {/* PID name */}
      <p className="truncate text-[10px] font-medium uppercase tracking-wider text-brand-muted">
        {def.name}
      </p>

      {/* Value + unit */}
      <div className="mt-0.5 flex items-baseline gap-1">
        <span className={`font-mono text-xl font-bold tabular-nums leading-none ${valueColor}`}>
          {displayValue}
        </span>
        <span className="text-[11px] text-brand-muted/70">{def.unit}</span>
      </div>

      {/* Anomaly badge */}
      {isAnomalous && status !== "normal" && (
        <span
          className={`absolute right-2 top-2 h-1.5 w-1.5 rounded-full ${
            status === "critical" ? "bg-brand-critical" : "bg-brand-warning"
          }`}
        />
      )}

      {/* SVG sparkline */}
      <svg
        viewBox={`0 0 ${SPARK_W} ${SPARK_H}`}
        className="mt-1.5 w-full overflow-visible"
        style={{ height: SPARK_H }}
        preserveAspectRatio="none"
      >
        {sparkPath ? (
          <path
            d={sparkPath}
            fill="none"
            stroke={sparkColor}
            strokeWidth={1.5}
            strokeLinecap="round"
            strokeLinejoin="round"
            opacity={0.85}
          />
        ) : (
          // Flat baseline when no history yet
          <line
            x1={0}
            y1={SPARK_H / 2}
            x2={SPARK_W}
            y2={SPARK_H / 2}
            stroke="#1A1A1A"
            strokeWidth={1}
            strokeDasharray="3 3"
          />
        )}
      </svg>
    </div>
  );
}
