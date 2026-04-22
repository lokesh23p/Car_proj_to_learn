"use client";

import { useState } from "react";
import { useTelemetryStore } from "@/store/telemetryStore";
import { Gauge, type PidDef } from "./Gauge";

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

// ── SensorDashboard ──────────────────────────────────────────────────────────

export function SensorDashboard() {
  const [open, setOpen] = useState(false);

  const livePids    = useTelemetryStore((s) => s.livePids);
  const pidHistory  = useTelemetryStore((s) => s.pidHistory);
  const anomalyFlags = useTelemetryStore((s) => s.anomalyFlags);

  const anomalySet = new Set(anomalyFlags);

  // Count how many gauges are in warning/critical
  const alertCount = PID_DEFS.filter((def) => anomalySet.has(def.pid)).length;

  return (
    <div
      className="pointer-events-auto w-full border-t border-neutral-800 bg-neutral-950/95 backdrop-blur-sm transition-all duration-300"
      style={{ height: open ? PANEL_HEIGHT + 36 : 36 }}
    >
      {/* ── Toggle bar ──────────────────────────────────────────────────────── */}
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex h-9 w-full items-center justify-between px-4 transition-colors hover:bg-neutral-900/60"
      >
        <div className="flex items-center gap-2.5">
          {/* Activity indicator */}
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              livePids.size > 0
                ? alertCount > 0
                  ? "bg-red-400 animate-pulse"
                  : "bg-green-400"
                : "bg-neutral-600"
            }`}
          />
          <span className="text-xs font-semibold text-neutral-300">
            Live Sensors
          </span>
          {livePids.size > 0 && (
            <span className="text-[10px] text-neutral-600">
              {PID_DEFS.length} PIDs
            </span>
          )}
          {alertCount > 0 && (
            <span className="rounded-full bg-red-800/60 px-1.5 py-0.5 text-[10px] font-bold text-red-300">
              {alertCount} alert{alertCount !== 1 ? "s" : ""}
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
                      isAlert ? "font-bold text-red-400" : "text-neutral-500"
                    }`}
                  >
                    {reading ? reading.value.toFixed(def.decimals ?? 1) : "—"}
                    <span className="ml-0.5 text-neutral-700">{def.unit}</span>
                  </span>
                );
              })}
            </div>
          )}
          <svg
            className={`h-4 w-4 text-neutral-500 transition-transform ${open ? "rotate-180" : ""}`}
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
          {livePids.size === 0 ? (
            <div className="flex h-full items-center justify-center">
              <p className="text-xs text-neutral-600">
                Sensor data streams automatically once connected.
              </p>
            </div>
          ) : (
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
          )}
        </div>
      )}
    </div>
  );
}
