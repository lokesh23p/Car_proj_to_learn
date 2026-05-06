"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { sendBridge } from "@/hooks/useBridge";
import { useSessionStore, type ConnectionStatus, type UxPhase } from "@/store/sessionStore";
import { statusTokens, surfaceTokens } from "@/styles/tokens";

function formatElapsed(ms: number): string {
  const totalSeconds = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${seconds.toString().padStart(2, "0")}`;
}

function formatMileage(value?: string): string {
  if (!value) return "";
  const numeric = Number(String(value).replaceAll(",", ""));
  if (!Number.isFinite(numeric)) return value;
  return Math.round(numeric).toLocaleString("en-US");
}

function statusDisplay(status: ConnectionStatus): {
  label: string;
  color: string;
  pulsing: boolean;
} {
  if (status === "connected") {
    return { label: "Connected", color: statusTokens.ok, pulsing: false };
  }
  if (status === "connecting") {
    return { label: "Connecting", color: statusTokens.warning, pulsing: true };
  }
  if (status === "error") {
    return { label: "Error", color: statusTokens.critical, pulsing: false };
  }
  return { label: "Disconnected", color: surfaceTokens.floating, pulsing: false };
}

function phaseBreadcrumbLabel(phase: UxPhase): string | null {
  if (phase === "active_scan") return "Connected > Scan Active";
  if (phase === "scan_results") return "Connected > Scan Complete";
  if (phase === "ai_analysis") return "Connected > Scan Complete > Analysis";
  if (phase === "confidence_gate") return "Connected > Analysis > Confidence Gate";
  if (phase === "diagnosis_review") return "Connected > Analysis > Diagnosis Review";
  if (phase === "repair_workflow") return "Connected > Diagnosis Review > Repair Active";
  if (phase === "step_failure_replan") return "Connected > Repair Active > Replan";
  if (phase === "session_completion") return "Connected > Repair Complete";
  return null;
}

export function VehicleHeader() {
  const sessionId = useSessionStore((s) => s.sessionId);
  const vin = useSessionStore((s) => s.vin);
  const make = useSessionStore((s) => s.vehicleMake);
  const model = useSessionStore((s) => s.vehicleModel);
  const year = useSessionStore((s) => s.vehicleYear);
  const mileage = useSessionStore((s) => s.vehicleMileage);
  const connectionStatus = useSessionStore((s) => s.connectionStatus);
  const scanProgress = useSessionStore((s) => s.scanProgress);
  const setScanProgress = useSessionStore((s) => s.setScanProgress);
  const uxPhase = useSessionStore((s) => s.uxPhase);

  const [sessionStartedAt, setSessionStartedAt] = useState<number | null>(null);
  const [elapsedMs, setElapsedMs] = useState(0);
  const previousScanProgress = useRef<string | null>(null);

  const isConnected = connectionStatus === "connected";
  const isScanning = scanProgress !== null;
  const status = statusDisplay(connectionStatus);
  const breadcrumb = phaseBreadcrumbLabel(uxPhase);
  const hidePreConnectCopy = uxPhase === "boot" || uxPhase === "vehicle_connection";

  useEffect(() => {
    if (scanProgress === "Connecting..." && previousScanProgress.current !== "Connecting...") {
      setSessionStartedAt(Date.now());
      setElapsedMs(0);
    }
    previousScanProgress.current = scanProgress;
  }, [scanProgress]);

  useEffect(() => {
    if (!sessionStartedAt || !isConnected) return;
    const tick = () => setElapsedMs(Date.now() - sessionStartedAt);
    tick();
    const interval = window.setInterval(tick, 1000);
    return () => window.clearInterval(interval);
  }, [isConnected, sessionStartedAt]);

  const vehicleIdentity = useMemo(() => {
    const hasVehicle = Boolean(vin || make || model || year);
    if (!hasVehicle) return null;
    const name = [make, model, year].filter(Boolean).join(" / ");
    const vinTail = vin ? vin.slice(-8).toUpperCase() : "";
    const mileageLabel = formatMileage(mileage);
    return { name: name || "Connected vehicle", vinTail, mileageLabel };
  }, [make, mileage, model, vin, year]);

  const handleScan = useCallback(() => {
    if (!isConnected || isScanning) return;
    setScanProgress("Connecting...");
    sendBridge("scan_request", {
      scan_type: "full",
      simulator: true,
      session_id: sessionId,
    }).catch((err) => {
      setScanProgress(null);
      console.warn("[vehicle-header] scan failed:", err);
    });
  }, [isConnected, isScanning, sessionId, setScanProgress]);

  return (
    <header
      className="fixed inset-x-0 top-0 z-40 flex h-12 items-center gap-4 border-b px-4 backdrop-blur-sm"
      style={{
        backgroundColor: `${surfaceTokens.overlay}F2`,
        borderColor: surfaceTokens.elevated,
        boxShadow: "0 0 18px rgba(0,229,255,0.08)",
      }}
    >
      <div className="flex shrink-0 items-center gap-3">
        <span className="font-display text-sm font-semibold tracking-[0.16em] text-brand-text">AUTODIAG</span>
        <span className="h-5 w-px" style={{ backgroundColor: surfaceTokens.elevated }} />
      </div>

      <div className="min-w-0 flex-1">
        {vehicleIdentity ? (
          <div className="flex min-w-0 items-baseline gap-2">
            <span className="truncate text-sm font-medium tracking-[0.03em] text-brand-text">
              {vehicleIdentity.name}
            </span>
            {vehicleIdentity.vinTail && (
              <span className="shrink-0 text-xs text-brand-muted">
                · VIN: {vehicleIdentity.vinTail}
              </span>
            )}
            {vehicleIdentity.mileageLabel && (
              <span className="shrink-0 text-xs text-brand-muted">
                · Mileage: {vehicleIdentity.mileageLabel} mi
              </span>
            )}
          </div>
        ) : !hidePreConnectCopy ? (
          <p className="truncate text-sm text-brand-muted">
            No vehicle connected — click Scan Vehicle
          </p>
        ) : (
          <p className="truncate text-sm text-brand-muted" aria-hidden />
        )}
      </div>

      <div className="flex shrink-0 items-center gap-3">
        <div className="enterprise-card flex items-center gap-3 rounded-md px-3 py-1.5">
          {breadcrumb && (
            <span className="hidden max-w-[280px] truncate text-[10px] text-brand-muted xl:block">
              {breadcrumb}
            </span>
          )}
          <div className="font-mono text-xs text-brand-muted">
            <span className="font-sans text-brand-muted">Session</span>
            <span className="ml-2 text-brand-text">{formatElapsed(elapsedMs)}</span>
          </div>
          <span className="h-4 w-px bg-brand-border/60" aria-hidden />
          <div className="flex items-center gap-2">
            <span
              className={`h-2.5 w-2.5 rounded-full ${status.pulsing ? "animate-pulse" : ""}`}
              style={{ backgroundColor: status.color }}
            />
            <span className="text-xs font-medium text-brand-text">{status.label}</span>
          </div>
        </div>

        {/* <button
          type="button"
          onClick={handleScan}
          disabled={!isConnected || isScanning}
          className="rounded-md bg-brand-accent px-3 py-1.5 text-xs font-semibold text-black transition-colors hover:bg-brand-accent/90 disabled:cursor-not-allowed disabled:opacity-45"
        >
          {isScanning ? scanProgress : "Scan Vehicle"}
        </button> */}
      </div>
    </header>
  );
}
