"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { sendBridge } from "@/hooks/useBridge";
import { useSessionStore, type ConnectionStatus } from "@/store/sessionStore";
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

  const [sessionStartedAt, setSessionStartedAt] = useState<number | null>(null);
  const [elapsedMs, setElapsedMs] = useState(0);
  const previousScanProgress = useRef<string | null>(null);

  const isConnected = connectionStatus === "connected";
  const isScanning = scanProgress !== null;
  const status = statusDisplay(connectionStatus);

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
      className="fixed inset-x-0 top-0 z-40 flex h-12 items-center gap-4 border-b px-4"
      style={{
        backgroundColor: surfaceTokens.overlay,
        borderColor: surfaceTokens.elevated,
      }}
    >
      <div className="flex shrink-0 items-center gap-3">
        <span className="text-sm font-semibold tracking-tight text-brand-text">AutoDiag</span>
        <span className="h-5 w-px" style={{ backgroundColor: surfaceTokens.elevated }} />
      </div>

      <div className="min-w-0 flex-1">
        {vehicleIdentity ? (
          <div className="flex min-w-0 items-baseline gap-2">
            <span className="truncate text-sm font-medium text-brand-text">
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
        ) : (
          <p className="truncate text-sm text-brand-muted">
            No vehicle connected — click Scan Vehicle
          </p>
        )}
      </div>

      <div className="flex shrink-0 items-center gap-4">
        <div className="font-mono text-xs text-brand-muted">
          <span className="font-sans text-brand-muted">Session</span>
          <span className="ml-2 text-brand-text">{formatElapsed(elapsedMs)}</span>
        </div>

        <div className="flex items-center gap-2">
          <span
            className={`h-2.5 w-2.5 rounded-full ${status.pulsing ? "animate-pulse" : ""}`}
            style={{ backgroundColor: status.color }}
          />
          <span className="text-xs font-medium text-brand-text">{status.label}</span>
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
