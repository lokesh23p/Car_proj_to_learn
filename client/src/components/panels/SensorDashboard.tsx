"use client";

import { useCallback, useEffect, useState } from "react";
import { useTelemetryStore, type RulEstimate } from "@/store/telemetryStore";
import { Gauge, type PidDef } from "./Gauge";
import { visibleRulEstimates } from "@/components/twin/rulOverlay";
import { surfaceTokens, statusTokens } from "@/styles/tokens";
import { gaugeStatusColor, mostCriticalReadingSummary } from "./gaugeMetrics";

// ── PID definitions ──────────────────────────────────────────────────────────
// Maps the string keys the simulator emits to display configuration.

const PID_DEFS: PidDef[] = [
  {
    pid: "RPM",
    name: "Engine RPM",
    unit: "rpm",
    min: 0,
    max: 8000,
    warningMax: 5500,
    criticalMax: 6500,
    decimals: 0,
  },
  {
    pid: "COOLANT_TEMP",
    name: "Coolant Temp",
    unit: "°C",
    min: 60,
    max: 135,
    warningMax: 100,
    criticalMax: 110,
    decimals: 1,
  },
  {
    pid: "INTAKE_TEMP",
    name: "Intake Air",
    unit: "°C",
    min: 0,
    max: 80,
    warningMax: 45,
    criticalMax: 60,
    decimals: 1,
  },
  {
    pid: "THROTTLE",
    name: "Throttle",
    unit: "%",
    min: 0,
    max: 100,
    warningMax: 85,
    criticalMax: 95,
    decimals: 1,
  },
  {
    pid: "MAF",
    name: "Mass Air Flow",
    unit: "g/s",
    min: 0,
    max: 40,
    warningMax: 25,
    criticalMax: 35,
    decimals: 2,
  },
  {
    pid: "BATTERY",
    name: "Battery V",
    unit: "V",
    min: 10,
    max: 16,
    warningMin: 12.0,
    criticalMin: 11.5,
    decimals: 2,
  },
  {
    pid: "ENGINE_LOAD",
    name: "Engine Load",
    unit: "%",
    min: 0,
    max: 100,
    warningMax: 80,
    criticalMax: 95,
    decimals: 1,
  },
  {
    pid: "FUEL_TRIM",
    name: "Short Fuel Trim",
    unit: "%",
    min: -30,
    max: 30,
    warningMax: 15,
    criticalMax: 25,
    warningMin: -15,
    criticalMin: -25,
    decimals: 1,
  },
];

const COMPACT_HEADER_PIDS: Array<{ pid: string; label: string; decimals: number }> = [
  { pid: "RPM", label: "RPM", decimals: 0 },
  { pid: "COOLANT_TEMP", label: "COOLANT", decimals: 1 },
  { pid: "INTAKE_TEMP", label: "INTAKE", decimals: 1 },
  { pid: "THROTTLE", label: "THROTTLE", decimals: 1 },
  { pid: "MAF", label: "MAF", decimals: 2 },
  { pid: "BATTERY", label: "BATTERY", decimals: 2 },
  { pid: "ENGINE_LOAD", label: "LOAD", decimals: 1 },
  { pid: "FUEL_TRIM", label: "FUEL TRIM", decimals: 1 },
];

// ── Panel height when open ───────────────────────────────────────────────────

const HEADER_HEIGHT = 52;
const PANEL_HEIGHT = 248;
const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8765";
const SHOW_SIMULATOR_MENU = process.env.NODE_ENV === "development";

type SensorFaultMode = "reset" | "overheat" | "misfire" | "lean";

interface SensorFaultOption {
  id: SensorFaultMode;
  label: string;
  description: string;
  accent: string;
}

const SENSOR_FAULT_OPTIONS: SensorFaultOption[] = [
  {
    id: "overheat",
    label: "Overheat",
    description: "Coolant climbs toward critical temperature.",
    accent: "border-brand-critical/50 bg-[#041218] text-brand-critical hover:border-brand-critical/80",
  },
  {
    id: "misfire",
    label: "Misfire",
    description: "RPM jitters and MAF intermittently drops.",
    accent: "border-brand-warning/50 bg-[#031014] text-brand-warning hover:border-brand-warning/80",
  },
  {
    id: "lean",
    label: "Lean",
    description: "Short fuel trim ramps high over time.",
    accent: "border-brand-gold/50 bg-[#020E12] text-brand-gold hover:border-brand-gold/80",
  },
  {
    id: "reset",
    label: "Reset",
    description: "Return live sensor stream to baseline.",
    accent: "border-brand-border bg-brand-surface text-brand-muted hover:bg-brand-border",
  },
];

interface SimulatorStatusResponse {
  active_fault?: string | null;
}

async function safeJson<T>(resp: Response): Promise<T | null> {
  const raw = await resp.text();
  if (!raw.trim()) return null;
  return JSON.parse(raw) as T;
}

function rulBarClass(estimate: RulEstimate): string {
  if (estimate.healthScore < 0.35 || estimate.degradationTrend === "critical") {
    return "bg-brand-critical";
  }
  if (estimate.healthScore < 0.75 || estimate.degradationTrend === "degrading") {
    return "bg-brand-gold";
  }
  return "bg-brand-lime";
}

function formatCompactPid(value: number | undefined, unit: string | undefined, decimals: number): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "--";
  return `${value.toFixed(decimals)}${unit ? ` ${unit}` : ""}`;
}

// ── SensorDashboard ──────────────────────────────────────────────────────────

export function SensorDashboard({
  forceOpen = false,
  onRequestCollapse,
}: {
  forceOpen?: boolean;
  onRequestCollapse?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [menuExpanded, setMenuExpanded] = useState(true);
  const [activeFault, setActiveFault] = useState<string | null>(null);
  const [menuLoading, setMenuLoading] = useState(false);
  const [menuError, setMenuError] = useState<string | null>(null);

  const livePids    = useTelemetryStore((s) => s.livePids);
  const pidHistory  = useTelemetryStore((s) => s.pidHistory);
  const anomalyFlags = useTelemetryStore((s) => s.anomalyFlags);
  const rulEstimates = useTelemetryStore((s) => s.rulEstimates);

  const anomalySet = new Set(anomalyFlags);

  // Count how many gauges are in warning/critical
  const alertCount = PID_DEFS.filter((def) => anomalySet.has(def.pid)).length;
  const visibleRul = visibleRulEstimates(rulEstimates);
  const isStreaming = livePids.size > 0;
  const readings = new Map<string, number>();
  livePids.forEach((reading, pid) => readings.set(pid, reading.value));
  const criticalSummary = mostCriticalReadingSummary(PID_DEFS, readings);
  const expanded = forceOpen || open;

  const loadSimulatorStatus = useCallback(async () => {
    if (!SHOW_SIMULATOR_MENU) return;
    try {
      const resp = await fetch(`${API_BASE_URL}/debug/simulator_status`, { method: "GET" });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await safeJson<SimulatorStatusResponse>(resp);
      setActiveFault(data?.active_fault ? String(data.active_fault) : null);
    } catch (err) {
      setMenuError(`Failed to load simulator sensor status (${String(err)})`);
    }
  }, []);

  useEffect(() => {
    void loadSimulatorStatus();
  }, [loadSimulatorStatus]);

  const triggerSensorFault = async (fault: SensorFaultMode) => {
    setMenuLoading(true);
    setMenuError(null);
    try {
      const resp = await fetch(`${API_BASE_URL}/debug/inject_fault`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ fault_name: fault }),
      });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      setActiveFault(fault === "reset" ? null : fault);
      setOpen(true);
    } catch (err) {
      setMenuError(`Failed to trigger sensor behavior (${String(err)})`);
    } finally {
      setMenuLoading(false);
    }
  };

  return (
    <div
      className="telemetry-shell pointer-events-auto w-full overflow-hidden border-t shadow-[0_-6px_20px_rgba(0,0,0,0.35)] backdrop-blur-sm transition-all duration-300"
      style={{
        height: forceOpen ? "fit-content" : expanded ? PANEL_HEIGHT + HEADER_HEIGHT : HEADER_HEIGHT,
        minHeight: forceOpen ? "fit-content" : undefined,
        backgroundColor: surfaceTokens.raised,
        borderColor: surfaceTokens.elevated,
      }}
    >
      {/* ── Toggle bar ──────────────────────────────────────────────────────── */}
      <div
        role="button"
        tabIndex={0}
        onClick={() => {
          if (!forceOpen) setOpen((v) => !v);
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            if (!forceOpen) setOpen((v) => !v);
          }
        }}
        className="flex w-full items-center gap-4 border-b border-sky-400/25 px-4 transition-colors hover:bg-sky-950/35"
        style={{ height: HEADER_HEIGHT }}
      >
        <div className="flex min-w-0 items-center gap-2.5">
          {/* Activity indicator */}
          <span
            className="h-2 w-2 shrink-0 rounded-full"
            style={{ backgroundColor: isStreaming ? statusTokens.ok : surfaceTokens.floating }}
          />
          <div className="flex min-w-0 flex-col">
            <span className="ui-title whitespace-nowrap text-[13px] font-semibold text-sky-100">
              Live Telemetry
            </span>
            <span className="text-[10px] uppercase tracking-[0.16em] text-brand-muted/80">
              Sensor Stream
            </span>
          </div>
        </div>

        {!expanded && (
          <div className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap pr-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {livePids.size > 0 ? (
              <div className="inline-flex items-center gap-1.5">
                {COMPACT_HEADER_PIDS.map((item) => {
                  const reading = livePids.get(item.pid);
                  return (
                    <span
                      key={item.pid}
                      className="inline-flex items-center gap-1 rounded-sm border border-brand-border/60 bg-brand-surface/40 px-1.5 py-0.5 font-mono text-[10px] text-brand-text"
                    >
                      <span className="uppercase tracking-wide text-sky-200/70">{item.label}</span>
                      <span>
                        {formatCompactPid(reading?.value, reading?.unit, item.decimals)}
                      </span>
                    </span>
                  );
                })}
              </div>
            ) : criticalSummary ? (
              <div className="inline-flex max-w-full items-center gap-1.5 rounded-sm border border-brand-border/60 bg-brand-surface/40 px-2 py-1 text-xs">
                <span
                  className="shrink-0 font-semibold uppercase"
                  style={{ color: gaugeStatusColor(criticalSummary.status) }}
                >
                  {criticalSummary.label}
                </span>
                <span className="truncate font-mono tabular-nums text-brand-text">{criticalSummary.value}</span>
                <span className="shrink-0 text-brand-muted/70">{criticalSummary.unit}</span>
              </div>
            ) : (
              <span className="inline-flex max-w-full rounded-sm border border-brand-border/60 bg-brand-surface/35 px-2 py-1 text-xs text-brand-muted">
                Waiting for telemetry stream
              </span>
            )}
          </div>
        )}

        <div className="ml-auto flex shrink-0 items-center gap-2">
          <span
            className="rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-brand-muted"
            style={{
              backgroundColor: surfaceTokens.elevated,
              borderColor: surfaceTokens.overlay,
            }}
          >
            {livePids.size} PID{livePids.size === 1 ? "" : "s"}
          </span>
          <span
            className="rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide"
            style={{
              borderColor: isStreaming ? `${statusTokens.ok}66` : surfaceTokens.overlay,
              color: isStreaming ? statusTokens.ok : "#7aa0aa",
              backgroundColor: isStreaming ? `${statusTokens.ok}14` : surfaceTokens.overlay,
            }}
          >
            {isStreaming ? "Connected" : "Idle"}
          </span>
          {alertCount > 0 && (
            <span
              className="rounded-full px-1.5 py-0.5 text-[10px] font-bold"
              style={{
                backgroundColor: `${statusTokens.critical}24`,
                color: statusTokens.critical,
              }}
            >
              {alertCount} alert{alertCount !== 1 ? "s" : ""}
            </span>
          )}
          {visibleRul.length > 0 && (
            <span className="rounded-full bg-brand-accent/20 px-1.5 py-0.5 text-[10px] font-bold text-brand-accent">
              {visibleRul.length} RUL
            </span>
          )}
          {!forceOpen && expanded && (
            <button
              type="button"
              onClick={(event) => {
                event.stopPropagation();
                setOpen(false);
              }}
              className="inline-flex h-5 w-5 items-center justify-center rounded-sm border border-brand-border/60 text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
              title="Collapse telemetry panel"
              aria-label="Collapse telemetry panel"
            >
              <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="none" aria-hidden>
                <path d="M4 10h12" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
              </svg>
            </button>
          )}
          {!expanded && (
            <span className="inline-flex items-center rounded-sm border border-brand-border/70 bg-brand-surface/45 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-brand-muted">
              Expand
            </span>
          )}
          {(expanded && forceOpen && onRequestCollapse) && (
            <button
              type="button"
              onClick={(event) => {
                event.stopPropagation();
                onRequestCollapse();
              }}
              className="inline-flex h-5 w-5 items-center justify-center rounded-sm border border-brand-border/60 text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
              title="Close telemetry panel"
              aria-label="Close telemetry panel"
            >
              <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="none" aria-hidden>
                <path d="M4 10h12" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
              </svg>
            </button>
          )}
          <svg
            className={`h-4 w-4 text-brand-muted transition-transform duration-300 ease-out ${expanded ? "rotate-180" : ""}`}
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
            strokeWidth={2}
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M5 15l7-7 7 7" />
          </svg>
        </div>
      </div>

      {/* ── Gauge grid ──────────────────────────────────────────────────────── */}
      {expanded && (
        <div
          className="overflow-y-auto px-4 py-3"
          style={{ height: forceOpen ? "auto" : PANEL_HEIGHT }}
        >
          {livePids.size === 0 ? (
            <div className="flex h-full items-center justify-center">
              <p className="text-xs text-brand-muted">
                Sensor data streams automatically once connected.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {visibleRul.length > 0 && (
                <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
                  {visibleRul.map((estimate) => (
                    <div
                      key={estimate.partUid}
                      className="rounded-md border border-brand-border bg-brand-surface/70 px-2 py-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-[10px] font-semibold text-brand-text">
                          {estimate.component}
                        </span>
                        <span className="text-[10px] tabular-nums text-brand-muted">
                          {Math.round(estimate.confidence * 100)}%
                        </span>
                      </div>
                      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-brand-border">
                        <div
                          className={`h-full ${rulBarClass(estimate)}`}
                          style={{ width: `${Math.round(estimate.healthScore * 100)}%` }}
                        />
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-2">
                        <span className="text-[10px] text-brand-muted">
                          {estimate.degradationTrend.replace("_", " ")}
                        </span>
                        <span className="text-[10px] tabular-nums text-brand-text">
                          {estimate.rulHours}h
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              <div className="rounded-md border border-brand-border/55 bg-brand-surface/35 p-2.5">
                <div className="mb-2 flex items-center justify-between">
                  <p className="text-[10px] uppercase tracking-[0.16em] text-brand-muted">
                    Telemetry Channels
                  </p>
                  <p className="text-[10px] text-brand-muted/80">
                    Real-time ECU feed
                  </p>
                </div>
                <div className="flex flex-wrap gap-3.5">
                {PID_DEFS.map((def) => {
                  const reading = livePids.get(def.pid);
                  const history = pidHistory[def.pid] ?? [];
                  const isAnomalous = anomalySet.has(def.pid);
                  return (
                    <Gauge
                      key={def.pid}
                      def={def}
                      value={reading?.value ?? null}
                      history={history}
                      isAnomalous={isAnomalous}
                    />
                  );
                })}
                </div>
              </div>
            </div>
          )}

          {SHOW_SIMULATOR_MENU && (
            <div className="mt-2 rounded-lg border border-brand-border/70 bg-brand-surface/60">
              <button
                onClick={() => setMenuExpanded((v) => !v)}
                className="flex w-full items-center justify-between px-2.5 py-2 text-left"
              >
                <div className="flex flex-col">
                  <span className="text-xs font-semibold tracking-wide text-brand-accent">
                    Simulator Sensor Menu
                  </span>
                  <span className="text-[10px] uppercase tracking-[0.14em] text-brand-muted/80">
                    Dev Controls
                  </span>
                </div>
                <span className="text-[11px] text-brand-muted">
                  {activeFault ? `Active: ${activeFault}` : menuExpanded ? "Hide" : "Show"}
                </span>
              </button>

              {menuExpanded && (
                <div className="border-t border-brand-border px-2.5 pb-2.5 pt-2">
                  <div className="grid grid-cols-2 gap-1.5 md:grid-cols-4">
                    {SENSOR_FAULT_OPTIONS.map((option) => {
                      const selected = activeFault === option.id;
                      return (
                        <button
                          key={option.id}
                          onClick={() => void triggerSensorFault(option.id)}
                          disabled={menuLoading}
                          className={`rounded-sm border px-2 py-1.5 text-left transition-colors disabled:opacity-40 ${option.accent} ${
                            selected ? "ring-1 ring-brand-accent/60" : ""
                          }`}
                        >
                          <span className="block text-[11px] font-semibold">{option.label}</span>
                          <span className="mt-0.5 block text-[10px] leading-snug opacity-75">
                            {option.description}
                          </span>
                        </button>
                      );
                    })}
                  </div>

                  <div className="mt-2 flex items-center justify-between gap-2">
                    <p className="text-[10px] text-brand-muted">
                      {activeFault
                        ? `Streaming simulator fault: ${activeFault}`
                        : "Sensor stream is at baseline."}
                    </p>
                    <button
                      onClick={() => void loadSimulatorStatus()}
                      disabled={menuLoading}
                      className="btn-enterprise px-2 py-1 text-[10px]"
                    >
                      Refresh
                    </button>
                  </div>

                  {menuError && <p className="mt-2 text-[10px] text-brand-critical">{menuError}</p>}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
