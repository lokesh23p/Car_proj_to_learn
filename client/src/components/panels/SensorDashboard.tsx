"use client";

import { useCallback, useEffect, useState } from "react";
import { useTelemetryStore, type RulEstimate } from "@/store/telemetryStore";
import { Gauge, type PidDef } from "./Gauge";
import { visibleRulEstimates } from "@/components/twin/rulOverlay";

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

// ── Panel height when open ───────────────────────────────────────────────────

const PANEL_HEIGHT = 196; // px — matches "200px tall when open" spec
const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8765";
const SHOW_SIMULATOR_MENU = process.env.NODE_ENV !== "production";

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
    accent: "border-brand-critical/50 bg-[#1a0000] text-brand-critical hover:border-brand-critical/80",
  },
  {
    id: "misfire",
    label: "Misfire",
    description: "RPM jitters and MAF intermittently drops.",
    accent: "border-brand-warning/50 bg-[#1a0800] text-brand-warning hover:border-brand-warning/80",
  },
  {
    id: "lean",
    label: "Lean",
    description: "Short fuel trim ramps high over time.",
    accent: "border-brand-gold/50 bg-[#1a1400] text-brand-gold hover:border-brand-gold/80",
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

function rulBarClass(estimate: RulEstimate): string {
  if (estimate.healthScore < 0.35 || estimate.degradationTrend === "critical") {
    return "bg-brand-critical";
  }
  if (estimate.healthScore < 0.75 || estimate.degradationTrend === "degrading") {
    return "bg-brand-gold";
  }
  return "bg-brand-lime";
}

// ── SensorDashboard ──────────────────────────────────────────────────────────

export function SensorDashboard() {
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

  const loadSimulatorStatus = useCallback(async () => {
    if (!SHOW_SIMULATOR_MENU) return;
    try {
      const resp = await fetch(`${API_BASE_URL}/debug/simulator_status`, { method: "GET" });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = (await resp.json()) as SimulatorStatusResponse;
      setActiveFault(data.active_fault ? String(data.active_fault) : null);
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
      className="pointer-events-auto w-full border-t border-brand-border bg-brand-black/95 backdrop-blur-sm transition-all duration-300"
      style={{ height: open ? PANEL_HEIGHT + 36 : 36 }}
    >
      {/* ── Toggle bar ──────────────────────────────────────────────────────── */}
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex h-9 w-full items-center justify-between px-4 transition-colors hover:bg-brand-surface/60"
      >
        <div className="flex items-center gap-2.5">
          {/* Activity indicator */}
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              livePids.size > 0
                ? alertCount > 0
                  ? "bg-brand-critical animate-pulse"
                  : "bg-brand-lime"
                : "bg-brand-muted"
            }`}
          />
          <span className="text-xs font-semibold text-brand-text">
            Live Sensors
          </span>
          {livePids.size > 0 && (
            <span className="text-[10px] text-brand-muted">
              {PID_DEFS.length} PIDs
            </span>
          )}
          {alertCount > 0 && (
            <span className="rounded-full bg-brand-critical/20 px-1.5 py-0.5 text-[10px] font-bold text-brand-critical">
              {alertCount} alert{alertCount !== 1 ? "s" : ""}
            </span>
          )}
          {visibleRul.length > 0 && (
            <span className="rounded-full bg-brand-accent/20 px-1.5 py-0.5 text-[10px] font-bold text-brand-accent">
              {visibleRul.length} RUL
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {!open && livePids.size > 0 && (
            // Mini sparkline row when collapsed — show one value per PID
            <div className="flex items-center gap-3 pr-2">
              {PID_DEFS.slice(0, 4).map((def) => {
                const reading = livePids.get(def.pid);
                const isAlert = anomalySet.has(def.pid);
                return (
                  <span
                    key={def.pid}
                    className={`text-[11px] tabular-nums ${
                      isAlert ? "font-bold text-brand-critical" : "text-brand-muted"
                    }`}
                  >
                    {reading ? reading.value.toFixed(def.decimals ?? 1) : "—"}
                    <span className="ml-0.5 text-brand-muted/50">{def.unit}</span>
                  </span>
                );
              })}
            </div>
          )}
          <svg
            className={`h-4 w-4 text-brand-muted transition-transform ${open ? "rotate-180" : ""}`}
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
            strokeWidth={2}
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M5 15l7-7 7 7" />
          </svg>
        </div>
      </button>

      {/* ── Gauge grid ──────────────────────────────────────────────────────── */}
      {open && (
        <div
          className="overflow-y-auto px-3 pb-2"
          style={{ height: PANEL_HEIGHT }}
        >
          {SHOW_SIMULATOR_MENU && (
            <div className="mb-2 rounded-lg border border-brand-border bg-brand-surface/60">
              <button
                onClick={() => setMenuExpanded((v) => !v)}
                className="flex w-full items-center justify-between px-2.5 py-2 text-left"
              >
                <span className="text-[11px] font-semibold tracking-wide text-brand-accent">
                  Simulator Sensor Menu
                </span>
                <span className="text-[10px] text-brand-muted">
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
                          className={`rounded-md border px-2 py-1.5 text-left transition-colors disabled:opacity-40 ${option.accent} ${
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
                      className="rounded-md border border-brand-border px-2 py-1 text-[10px] text-brand-text hover:bg-brand-surface disabled:opacity-40"
                    >
                      Refresh
                    </button>
                  </div>

                  {menuError && <p className="mt-2 text-[10px] text-brand-critical">{menuError}</p>}
                </div>
              )}
            </div>
          )}

          {livePids.size === 0 ? (
            <div className="flex h-full items-center justify-center">
              <p className="text-xs text-brand-muted">
                Sensor data streams automatically once connected.
              </p>
            </div>
          ) : (
            <div className="space-y-2">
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
              <div className="grid grid-cols-4 gap-2 lg:grid-cols-8">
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
          )}
        </div>
      )}
    </div>
  );
}
