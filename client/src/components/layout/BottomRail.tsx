"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { SensorDashboard } from "@/components/panels/SensorDashboard";
import { WorkflowPanel } from "@/components/panels/WorkflowPanel";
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
  if (severity === "critical") return "border-brand-critical/60 bg-[#1a0000] text-brand-critical";
  if (severity === "high") return "border-brand-warning/60 bg-[#1a0800] text-brand-warning";
  if (severity === "medium") return "border-brand-gold/60 bg-[#1a1400] text-brand-gold";
  return "border-brand-accent/40 bg-[#001a1a] text-brand-accent";
}

function formatPid(reading: PidReading | undefined, decimals = 0): string {
  if (!reading) return "--";
  return `${reading.value.toFixed(decimals)} ${reading.unit}`;
}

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
      className="flex h-8 w-full items-center gap-3 border-b px-4 text-left transition-colors hover:bg-brand-surface/60"
      style={{
        backgroundColor: surfaceTokens.raised,
        borderColor: surfaceTokens.elevated,
      }}
    >
      <span className="min-w-0 flex-1 truncate text-xs font-semibold text-brand-text">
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
  const rpm = livePids.get("RPM");
  const coolant = livePids.get("COOLANT_TEMP");
  const hasAlert = anomalyFlags.length > 0;

  return (
    <button
      type="button"
      onClick={onExpand}
      className="flex h-12 w-full items-center gap-5 border-b px-4 text-left transition-colors hover:bg-brand-surface/60"
      style={{
        backgroundColor: surfaceTokens.raised,
        borderColor: surfaceTokens.elevated,
      }}
    >
      <span
        className="h-2.5 w-2.5 shrink-0 rounded-full"
        style={{ backgroundColor: hasAlert ? statusTokens.warning : statusTokens.ok }}
      />
      <span className="text-xs font-semibold text-brand-text">Live Telemetry</span>
      <span className="font-mono text-xs text-brand-muted">
        RPM <span className="text-brand-text">{formatPid(rpm, 0)}</span>
      </span>
      <span className="font-mono text-xs text-brand-muted">
        COOLANT <span className="text-brand-text">{formatPid(coolant, 1)}</span>
      </span>
      <span className="ml-auto text-[11px] text-brand-muted">Expand</span>
    </button>
  );
}

export function BottomRail() {
  const diagnoses = useSessionStore((s) => s.diagnoses);
  const isWorkflowActive = useSessionStore((s) => s.isWorkflowActive);
  const [sensorsExpanded, setSensorsExpanded] = useState(false);

  const mode = railMode(diagnoses, isWorkflowActive);
  const topDiagnosis = diagnoses[0] ?? null;

  useEffect(() => {
    if (mode !== "REPAIR_ACTIVE") {
      setSensorsExpanded(false);
      return;
    }
    if (!sensorsExpanded) return;
    const timeout = window.setTimeout(() => setSensorsExpanded(false), 8000);
    return () => window.clearTimeout(timeout);
  }, [mode, sensorsExpanded]);

  const railHeight = useMemo(() => {
    if (mode === "REPAIR_ACTIVE") return "35vh";
    return "fit-content";
  }, [mode]);

  return (
    <div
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
              <SensorDashboard forceOpen />
            </div>
          ) : (
            <MiniSensorStrip onExpand={() => setSensorsExpanded(true)} />
          )}
          <div className="min-h-0 flex-1 overflow-hidden">
            <WorkflowPanel />
          </div>
        </>
      ) : (
        <SensorDashboard forceOpen />
      )}
    </div>
  );
}
