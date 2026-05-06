"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { SensorDashboard } from "@/components/panels/SensorDashboard";
import { useSessionStore, type Diagnosis, type DtcSeverity } from "@/store/sessionStore";
import { useTelemetryStore, type PidReading } from "@/store/telemetryStore";
import { statusTokens, surfaceTokens } from "@/styles/tokens";

type RailMode = "IDLE" | "DIAGNOSING" | "REPAIR_ACTIVE";

function railMode(diagnoses: Diagnosis[], isWorkflowActive: boolean): RailMode {
  if (isWorkflowActive) return "REPAIR_ACTIVE";
  if (diagnoses.length > 0) return "DIAGNOSING";
  return "IDLE";
}

function severityFor(diagnosis: Diagnosis): DtcSeverity {
  if (diagnosis.severity) return diagnosis.severity;
  return diagnosis.safetyCritical ? "critical" : "medium";
}

function severityClass(severity: DtcSeverity): string {
  if (severity === "critical") return "border-brand-critical/60 bg-[#041218] text-brand-critical";
  if (severity === "high") return "border-brand-warning/60 bg-[#031014] text-brand-warning";
  if (severity === "medium") return "border-brand-gold/60 bg-[#020E12] text-brand-gold";
  return "border-brand-accent/40 bg-[#001a1a] text-brand-accent";
}

function formatPid(reading: PidReading | undefined, decimals = 0): string {
  if (!reading) return "--";
  return `${reading.value.toFixed(decimals)} ${reading.unit}`;
}

const MINI_STRIP_PIDS: Array<{ key: string; label: string; decimals: number }> = [
  { key: "RPM", label: "RPM", decimals: 0 },
  { key: "COOLANT_TEMP", label: "Coolant", decimals: 1 },
  { key: "INTAKE_TEMP", label: "Intake", decimals: 1 },
  { key: "THROTTLE", label: "Throttle", decimals: 1 },
  { key: "MAF", label: "MAF", decimals: 2 },
  { key: "BATTERY", label: "Battery", decimals: 2 },
  { key: "ENGINE_LOAD", label: "Load", decimals: 1 },
  { key: "FUEL_TRIM", label: "Fuel Trim", decimals: 1 },
];

function DiagnosisRailBar({ diagnosis }: { diagnosis: Diagnosis }) {
  const severity = severityFor(diagnosis);

  const handleClick = useCallback(() => {
    document.getElementById("autodiag-right-panel")?.scrollTo({
      top: 0,
      behavior: "smooth",
    });
  }, []);

  return (
    <button
      type="button"
      onClick={handleClick}
      className="enterprise-card flex h-8 w-full items-center gap-3 border-b px-4 text-left transition-colors hover:bg-brand-surface/60"
      style={{
        backgroundColor: surfaceTokens.raised,
        borderColor: surfaceTokens.elevated,
      }}
    >
      <span className="ui-title min-w-0 flex-1 truncate text-xs font-semibold text-brand-text">
        {diagnosis.summary}
      </span>
      <span className="shrink-0 font-mono text-[11px] text-brand-muted">
        {Math.round(diagnosis.confidence * 100)}%
      </span>
      <span className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold ${severityClass(severity)}`}>
        {severity.toUpperCase()}
      </span>
    </button>
  );
}

function MiniSensorStrip({ onExpand }: { onExpand: () => void }) {
  const livePids = useTelemetryStore((s) => s.livePids);
  const anomalyFlags = useTelemetryStore((s) => s.anomalyFlags);
  const hasAlert = anomalyFlags.length > 0;

  return (
    <button
      type="button"
      onClick={onExpand}
      className="telemetry-shell group flex h-14 w-full items-center gap-3 border-b px-3 text-left transition-colors hover:bg-brand-surface/60"
      style={{
        backgroundColor: surfaceTokens.raised,
        borderColor: surfaceTokens.elevated,
      }}
    >
      <span
        className="h-2.5 w-2.5 shrink-0 rounded-full shadow-[0_0_10px_rgba(56,189,248,0.8)]"
        style={{ backgroundColor: hasAlert ? statusTokens.warning : statusTokens.ok }}
      />
      <span className="ui-title text-xs font-semibold text-[#dbeafe]">Live Telemetry</span>
      <div className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap pr-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        <div className="inline-flex items-center gap-1.5">
          {MINI_STRIP_PIDS.map((pid) => (
            <span
              key={pid.key}
              className="telemetry-chip inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 font-mono text-[11px] transition-colors duration-150 group-hover:border-sky-300/70 group-hover:bg-sky-950/60"
            >
              <span className="uppercase tracking-wide text-sky-200/70">{pid.label}</span>
              <span className="text-sky-100">{formatPid(livePids.get(pid.key), pid.decimals)}</span>
            </span>
          ))}
        </div>
      </div>
      <span className="ui-label ml-auto rounded-sm border border-sky-300/35 bg-sky-900/35 px-2 py-0.5 text-[10px] uppercase tracking-wide text-sky-100/80 transition-colors duration-150 group-hover:border-sky-300/75 group-hover:bg-sky-900/65 group-hover:text-sky-50">
        Expand
      </span>
    </button>
  );
}

export function BottomRail({ forceCompact = false }: { forceCompact?: boolean }) {
  const diagnoses = useSessionStore((s) => s.diagnoses);
  const isWorkflowActive = useSessionStore((s) => s.isWorkflowActive);
  const sensorRailPeekNonce = useSessionStore((s) => s.sensorRailPeekNonce);
  const [sensorsExpanded, setSensorsExpanded] = useState(false);

  const mode = railMode(diagnoses, isWorkflowActive);
  const topDiagnosis = diagnoses[0] ?? null;

  useEffect(() => {
    if (sensorRailPeekNonce === 0) return;
    document.getElementById("autodiag-bottom-rail")?.scrollIntoView({
      behavior: "smooth",
      block: "nearest",
    });
    if (useSessionStore.getState().isWorkflowActive) setSensorsExpanded(true);
  }, [sensorRailPeekNonce]);

  useEffect(() => {
    if (mode !== "REPAIR_ACTIVE") {
      setSensorsExpanded(false);
    }
  }, [mode]);

  const railHeight = useMemo(() => {
    if (mode === "REPAIR_ACTIVE") return sensorsExpanded ? "35vh" : "fit-content";
    return "fit-content";
  }, [mode, sensorsExpanded]);

  return (
    <div
      id="autodiag-bottom-rail"
      className="flex max-h-[35vh] min-h-12 w-full flex-col overflow-y-auto transition-[height,max-height] duration-300 ease-in-out"
      style={{
        height: railHeight,
        backgroundColor: surfaceTokens.raised,
      }}
      data-rail-mode={mode}
    >
      {mode === "DIAGNOSING" && topDiagnosis && (
        <DiagnosisRailBar diagnosis={topDiagnosis} />
      )}

      {mode === "REPAIR_ACTIVE" ? (
        <>
          {sensorsExpanded ? (
            <div className="max-h-[35vh] shrink-0 overflow-y-auto">
              <SensorDashboard forceOpen onRequestCollapse={() => setSensorsExpanded(false)} />
            </div>
          ) : (
            <MiniSensorStrip onExpand={() => setSensorsExpanded(true)} />
          )}
        </>
      ) : forceCompact ? (
        <MiniSensorStrip onExpand={() => {}} />
      ) : (
        <SensorDashboard />
      )}
    </div>
  );
}
