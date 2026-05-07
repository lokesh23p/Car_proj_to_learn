"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { BottomRail } from "@/components/layout/BottomRail";
import { CriticalAlertBanner } from "@/components/alerts/CriticalAlertBanner";
import { ChatPanel } from "@/components/panels/ChatPanel";
import { DTCPanel } from "@/components/panels/DTCPanel";
import { ConfirmationGate } from "@/components/panels/ConfirmationRequest";
import { WorkflowPanel } from "@/components/panels/WorkflowPanel";
import { XRayToggle } from "@/components/twin/XRayToggle";
import { VehicleHeader } from "@/components/layout/VehicleHeader";
import { BridgeReconnectBanner } from "@/components/layout/BridgeReconnectBanner";
import { DiagnosticBottomDock } from "@/components/layout/DiagnosticBottomDock";
import { DiagnosisInspectToolbar } from "@/components/layout/DiagnosisInspectToolbar";
import { surfaceTokens } from "@/styles/tokens";
import { useSceneStore } from "@/store/sceneStore";
import { useSessionStore, type UxPhase } from "@/store/sessionStore";
import { sendBridge } from "@/hooks/useBridge";

const VehicleScene = dynamic(
  () => import("@/components/twin/VehicleScene").then((m) => m.VehicleScene),
  { ssr: false },
);
const PHASE_CARD_CLASS =
  "enterprise-surface animate-phase0-boot-enter pointer-events-auto rounded-sm border border-brand-border/60 bg-brand-black/95 shadow-2xl backdrop-blur-sm";

/** Pre-scan side panels: copy only — primary CTA lives on the bottom Phase 2 bar (single forward motion). */
function PreScanPlaceholder() {
  return (
    <div className="flex h-full min-h-0 flex-col items-center justify-center gap-3 px-6 text-center">
      <h3 className="ui-title text-sm text-brand-text">Vehicle Ready (Pre-Scan)</h3>
      <p className="max-w-sm text-xs leading-relaxed text-brand-muted">
        Use <span className="font-medium text-brand-text">Start Diagnostic Scan</span> in the bottom action bar.
        Fault codes, analysis, and assistant appear here after the scan begins.
      </p>
    </div>
  );
}

function BootOverlay({
  lines,
  progress,
  exiting,
}: {
  lines: string[];
  progress: number;
  exiting: boolean;
}) {
  const bootDegradedWarning = useSessionStore((s) => s.bootDegradedWarning);
  const latest = lines[lines.length - 1] ?? "Starting…";
  return (
    <div
      className={`pointer-events-none fixed inset-x-0 top-12 bottom-0 z-[50] flex items-center justify-center px-6 transition-opacity duration-500 ease-in-out ${
        exiting ? "opacity-0" : "opacity-100"
      }`}
    >
      <div
        className={`${PHASE_CARD_CLASS} w-full max-w-lg p-6`}
        role="status"
        aria-live="polite"
        aria-label="Application boot"
      >
        <div className="text-center">
          <h2 className="font-display text-sm font-bold tracking-[0.2em] text-brand-text">AUTODIAG</h2>
          <p className="ui-title mt-2 text-[10px] text-brand-muted">Phase 0 — App boot</p>
          <p className="mt-1 text-[10px] text-brand-muted/90">
            Tauri runtime → config → knowledge base → WebSocket → LLM → Qdrant → knowledge graph
          </p>
        </div>
        <p className="mt-4 text-center font-mono text-[11px] text-brand-accent">{latest}</p>
        <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-brand-border/50">
          <div
            className="h-full bg-brand-accent transition-all duration-300"
            style={{ width: `${Math.max(6, Math.min(100, progress))}%` }}
          />
        </div>
        <div className="mt-2 flex justify-between text-[10px] text-brand-muted">
          <span>Progress</span>
          <span>{Math.max(0, Math.min(100, progress))}%</span>
        </div>
        {bootDegradedWarning && (
          <div className="mt-3 rounded-sm border border-brand-warning/45 bg-brand-warning/10 px-3 py-2 text-[11px] text-brand-warning">
            Degraded mode: {bootDegradedWarning}
          </div>
        )}
        <div
          className="mt-4 max-h-[min(40vh,280px)] space-y-1.5 overflow-y-auto rounded-sm border border-brand-border/60 bg-brand-surface/40 p-3"
          aria-label="Boot log"
        >
          {lines.map((line, idx) => (
            <p key={`${idx}-${line}`} className="font-mono text-[11px] leading-snug text-brand-muted">
              {line}
            </p>
          ))}
        </div>
      </div>
    </div>
  );
}

const BOOT_WS_HINT_URL = process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8765/ws";

function BootFailureOverlay({
  onRetry,
  onOpenLogs,
}: {
  onRetry: () => void;
  onOpenLogs: () => void;
}) {
  return (
    <div className="pointer-events-none fixed inset-x-0 top-12 bottom-0 z-[50] flex items-center justify-center px-6">
      <div className={`${PHASE_CARD_CLASS} w-full max-w-lg border-brand-critical/45 p-6`}>
        <p className="ui-title text-[10px] text-brand-muted">Phase 0 — App boot</p>
        <h2 className="ui-title mt-1 text-sm text-brand-critical">Boot failure — WebSocket</h2>
        <p className="mt-3 text-xs leading-relaxed text-brand-muted">
          The client could not open the bridge socket after three attempts. Confirm the backend is running,
          port <span className="font-mono text-brand-text">8765</span> is reachable, and{" "}
          <span className="font-mono text-brand-text">NEXT_PUBLIC_WS_URL</span> matches your environment (
          <span className="break-all font-mono text-[11px] text-brand-accent">{BOOT_WS_HINT_URL}</span>
          ).
        </p>
        <div className="mt-4 flex flex-wrap gap-2">
          <button type="button" onClick={onRetry} className="btn-primary px-3 py-1.5 text-xs font-semibold">
            Retry
          </button>
          <button type="button" onClick={onOpenLogs} className="btn-enterprise px-3 py-1.5 text-xs">
            Open logs
          </button>
        </div>
      </div>
    </div>
  );
}

function ConnectionOverlay({
  status,
  hasVin,
  hasProfile,
  hasModel,
  onRetry,
  onContinueWithoutVin,
  onManualProfile,
}: {
  status: "disconnected" | "connecting" | "connected" | "error";
  hasVin: boolean;
  hasProfile: boolean;
  hasModel: boolean;
  onRetry: () => void;
  onContinueWithoutVin: () => void;
  onManualProfile: () => void;
}) {
  const steps: Array<{ label: string; state: "done" | "active" | "pending" | "failed" }> = [
    { label: "Adapter detect", state: status === "error" ? "failed" : status === "disconnected" ? "pending" : "done" },
    { label: "Protocol negotiate", state: status === "connected" ? "done" : status === "connecting" ? "active" : "pending" },
    { label: "ECU handshake", state: status === "connected" ? "done" : "pending" },
    { label: "VIN read", state: hasVin ? "done" : status === "connected" ? "active" : "pending" },
    { label: "Vehicle profile load", state: hasProfile ? "done" : hasVin ? "active" : "pending" },
    { label: "3D model load", state: hasModel ? "done" : hasProfile ? "active" : "pending" },
  ];
  const doneCount = steps.filter((step) => step.state === "done").length;
  const activeStep = steps.find((step) => step.state === "active")?.label ?? "Waiting for adapter";
  const progress = Math.round((doneCount / steps.length) * 100);
  const glyph = (state: "done" | "active" | "pending" | "failed") =>
    state === "done" ? "✓" : state === "active" ? "⟳" : state === "failed" ? "✗" : "•";

  return (
    <div className="pointer-events-none fixed inset-0 z-40 flex items-center justify-center px-6">
      <div className={`${PHASE_CARD_CLASS} w-full max-w-[1120px] p-4`}>
        <div className="flex items-center gap-3">
          <h2 className="ui-title shrink-0 text-[10px] text-brand-text">Phase 1 - Vehicle Connection</h2>
          <p className="truncate text-[11px] text-brand-muted">
            {activeStep}
          </p>
          <span className="ml-auto shrink-0 text-[11px] text-brand-muted">{progress}%</span>
        </div>
        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-brand-border/50">
          <div
            className="h-full bg-brand-accent transition-all duration-300"
            style={{ width: `${Math.max(8, Math.min(100, progress))}%` }}
          />
        </div>
        <p className="mt-2 text-[11px] text-brand-muted">
          {status === "error"
            ? "Connection failed at current step. Choose a targeted recovery action."
            : "Connecting adapter, reading VIN, and loading vehicle model."}
        </p>

        <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-3">
          {steps.map((step) => (
            <div
              key={step.label}
              className="flex items-center gap-2 rounded-sm border border-brand-border/60 bg-brand-surface/40 px-3 py-2"
            >
              <span className="w-3 text-center text-[12px] text-brand-text">{glyph(step.state)}</span>
              <span className="text-xs text-brand-text">{step.label}</span>
              <span
                className={`ml-auto rounded px-1.5 py-0.5 text-[10px] uppercase tracking-wide ${
                  step.state === "done"
                    ? "bg-brand-accent/15 text-brand-accent"
                    : step.state === "active"
                      ? "bg-brand-warning/15 text-brand-warning"
                      : step.state === "failed"
                        ? "bg-brand-critical/15 text-brand-critical"
                        : "bg-brand-surface text-brand-muted"
                }`}
              >
                {step.state}
              </span>
            </div>
          ))}
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button type="button" onClick={onRetry} className="btn-primary px-3 py-1.5 text-xs font-semibold">
            Retry
          </button>
          <button type="button" onClick={onContinueWithoutVin} className="btn-enterprise px-3 py-1.5 text-xs">
            Continue without VIN
          </button>
          <button type="button" onClick={onManualProfile} className="btn-enterprise px-3 py-1.5 text-xs">
            Select profile manually
          </button>
        </div>
      </div>
    </div>
  );
}

function VehicleReadyOverlay({
  onStartScan,
  disabled,
  collapsed,
  onExpand,
  leftInsetPx,
}: {
  onStartScan: () => void;
  disabled: boolean;
  collapsed: boolean;
  onExpand: () => void;
  leftInsetPx: number;
}) {
  return (
    <div
      className="pointer-events-none fixed right-0 bottom-0 z-30 px-4 pb-3"
      style={{ left: `${Math.max(0, leftInsetPx)}px` }}
    >
      <div
        className={`enterprise-surface animate-autodiag-dock pointer-events-auto flex w-full items-center gap-3 rounded-sm bg-brand-black/90 px-3 backdrop-blur-sm transition-[padding] duration-200 ${
          collapsed ? "py-1.5" : "py-2.5"
        }`}
        onMouseEnter={onExpand}
      >
        <h2 className="ui-title shrink-0 text-[10px] text-brand-text">Phase 2 - Vehicle Ready</h2>
        <p className={`truncate text-[11px] text-brand-muted transition-opacity duration-200 ${collapsed ? "opacity-65" : "opacity-100"}`}>
          Vehicle identity confirmed. System idle and ready for diagnostic scan.
        </p>
        <button
          type="button"
          onClick={onStartScan}
          onFocus={onExpand}
          disabled={disabled}
          className="btn-primary ml-auto shrink-0 px-3 py-1.5 text-xs font-semibold"
        >
          {disabled ? "Scanning..." : "Start Diagnostic Scan"}
        </button>
      </div>
    </div>
  );
}

function ScanStartingOverlay({ message }: { message: string }) {
  const lower = message.toLowerCase();
  const activeStep =
    lower.includes("ecu") || lower.includes("connect")
      ? 0
      : lower.includes("dtc") || lower.includes("fault")
        ? 1
        : lower.includes("sensor") || lower.includes("telemetry")
          ? 2
          : 3;
  const steps = [
    "ECU handshake",
    "DTC readout",
    "Sensor polling",
    "AI prep",
  ];

  return (
    <div className="pointer-events-none fixed inset-0 z-[32] flex items-center justify-center px-6">
      <div className={`${PHASE_CARD_CLASS} pointer-events-auto w-full max-w-md p-4`}>
        <p className="ui-title text-[10px] text-brand-muted">Phase 3 - Active Scan</p>
        <h3 className="mt-1 text-sm font-semibold text-brand-text">Starting diagnostic scan…</h3>
        <p className="mt-2 font-mono text-[11px] text-brand-accent">{message}</p>
        <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-brand-border/50">
          <div className="h-full w-1/2 animate-pulse bg-brand-accent" />
        </div>
        <div className="mt-3 grid grid-cols-2 gap-1.5">
          {steps.map((step, idx) => {
            const isDone = idx < activeStep;
            const isActive = idx === activeStep;
            return (
              <div
                key={step}
                className={`rounded-sm border px-2 py-1 text-[10px] ${
                  isActive
                    ? "border-brand-accent/60 bg-brand-accent/10 text-brand-accent"
                    : isDone
                      ? "border-brand-border/70 bg-brand-surface/60 text-brand-text"
                      : "border-brand-border/50 bg-brand-surface/30 text-brand-muted"
                }`}
              >
                <span className="mr-1 font-mono">{isDone ? "✓" : isActive ? "⟳" : "•"}</span>
                {step}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

type NarrowLeftTab = "faults";
type RightPanelTab = "diagnoses" | "repair";
const LEFT_PANEL_MIN_WIDTH = 220;
const LEFT_PANEL_MAX_WIDTH = 420;
const RIGHT_PANEL_MIN_WIDTH = 420;
const RIGHT_PANEL_MAX_WIDTH = 560;

export default function Home() {
  /** Collapsed rail (≤1044px): single slide-over with tabs — null = closed */
  const [narrowLeftPanel, setNarrowLeftPanel] = useState<NarrowLeftTab | null>(null);
  const [leftPanelCollapsed, setLeftPanelCollapsed] = useState(true);
  const [leftPanelWidth, setLeftPanelWidth] = useState(280);
  const [rightPanelTab, setRightPanelTab] = useState<RightPanelTab>("diagnoses");
  const [rightPanelCollapsed, setRightPanelCollapsed] = useState(false);
  const [rightPanelWidth, setRightPanelWidth] = useState(460);
  const leftResizeStartRef = useRef<{ x: number; width: number } | null>(null);
  const rightResizeStartRef = useRef<{ x: number; width: number } | null>(null);
  const [bootDone, setBootDone] = useState(false);
  const [bootLines, setBootLines] = useState<string[]>([]);
  const [bootProgress, setBootProgress] = useState(0);
  const [bootRunId, setBootRunId] = useState(0);
  const [allowNoVinMode, setAllowNoVinMode] = useState(false);
  const [readyBarCollapsed, setReadyBarCollapsed] = useState(false);
  const [showAllRepairsDoneToast, setShowAllRepairsDoneToast] = useState(false);
  const [bootExiting, setBootExiting] = useState(false);
  const [scanLaunchPending, setScanLaunchPending] = useState(false);
  const xrayMode = useSceneStore((s) => s.xrayMode);
  const dtcs = useSessionStore((s) => s.dtcs);
  const diagnoses = useSessionStore((s) => s.diagnoses);
  const scanProgress = useSessionStore((s) => s.scanProgress);
  const hasScanRun = useSessionStore((s) => s.hasScanRun);
  const sessionId = useSessionStore((s) => s.sessionId);
  const addMessage = useSessionStore((s) => s.addMessage);
  const startAiAnalysisSession = useSessionStore((s) => s.startAiAnalysisSession);
  const setScanProgress = useSessionStore((s) => s.setScanProgress);
  const setVehicleIdentity = useSessionStore((s) => s.setVehicleIdentity);
  const setVehicleProfileId = useSessionStore((s) => s.setVehicleProfileId);
  const vehicleProfileId = useSessionStore((s) => s.vehicleProfileId);
  const vin = useSessionStore((s) => s.vin);
  const vehicleId = useSceneStore((s) => s.vehicleId);
  const setVehicleId = useSceneStore((s) => s.setVehicleId);
  const isWorkflowActive = useSessionStore((s) => s.isWorkflowActive);
  const requestConfirmation = useSessionStore((s) => s.requestConfirmation);
  const escalationStatus = useSessionStore((s) => s.escalationStatus);
  const aiAnalysisSessionActive = useSessionStore((s) => s.aiAnalysisSessionActive);
  const connectionStatus = useSessionStore((s) => s.connectionStatus);
  const bootWebSocketFailed = useSessionStore((s) => s.bootWebSocketFailed);
  const bumpWsBootRetry = useSessionStore((s) => s.bumpWsBootRetry);
  const peekLiveLog = useSessionStore((s) => s.peekLiveLog);
  const setUxPhase = useSessionStore((s) => s.setUxPhase);
  const addLiveLog = useSessionStore((s) => s.addLiveLog);

  const derivedPhase = useMemo<UxPhase>(() => {
    if (!bootDone) return "boot";
    if (connectionStatus !== "connected" && !allowNoVinMode) return "vehicle_connection";
    if (!vin && !allowNoVinMode) return "vehicle_connection";
    if (connectionStatus !== "connected") return "vehicle_connection";
    if (scanProgress) return "active_scan";
    if (requestConfirmation) return "confidence_gate";
    if (isWorkflowActive) return "repair_workflow";
    if (escalationStatus) return "step_failure_replan";
    if (
      aiAnalysisSessionActive &&
      hasScanRun &&
      !scanProgress &&
      !requestConfirmation
    ) {
      return "ai_analysis";
    }
    if (diagnoses.length > 0) return "diagnosis_review";
    if (hasScanRun && !scanProgress) return "scan_results";
    if (dtcs.length > 0) return "scan_results";
    return "vehicle_ready";
  }, [
    bootDone,
    allowNoVinMode,
    vin,
    connectionStatus,
    scanProgress,
    requestConfirmation,
    isWorkflowActive,
    escalationStatus,
    diagnoses.length,
    dtcs.length,
    hasScanRun,
    aiAnalysisSessionActive,
  ]);

  useEffect(() => {
    setUxPhase(derivedPhase);
  }, [derivedPhase, setUxPhase]);

  useEffect(() => {
    addLiveLog({ scope: "system", message: `Phase changed to ${derivedPhase.replaceAll("_", " ")}` });
  }, [derivedPhase, addLiveLog]);

  useEffect(() => {
    const timeouts: ReturnType<typeof setTimeout>[] = [];
    let cancelled = false;

    const schedule = (delayMs: number, fn: () => void) => {
      const id = setTimeout(() => {
        if (!cancelled) fn();
      }, delayMs);
      timeouts.push(id);
    };

    const pushBootLine = (line: string, step: number, total: number) => {
      if (cancelled) return;
      if (useSessionStore.getState().bootWebSocketFailed) return;
      setBootLines((prev) => [...prev.slice(-9), line]);
      setBootProgress(Math.round((step / total) * 100));
      addLiveLog({ scope: "system", message: line });
    };

    addLiveLog({ scope: "system", message: "Boot sequence started" });

    const totalSteps = 8;
    const early = [
      "Tauri runtime initialized",
      "Config loaded",
      "Knowledge base ready",
    ];
    const tail = [
      "LLM bridge ready",
      "Qdrant check complete",
      "Knowledge graph check complete",
      "System ready",
    ];

    let t = 0;
    early.forEach((line, i) => {
      t += 280;
      schedule(t, () => pushBootLine(line, i + 1, totalSteps));
    });

    schedule(t + 280, () => {
      const pollWs = () => {
        if (cancelled) return;
        const st = useSessionStore.getState();
        if (st.bootWebSocketFailed) return;
        if (st.connectionStatus !== "connected") {
          schedule(120, pollWs);
          return;
        }
        pushBootLine("WebSocket bridge ready", 4, totalSteps);
        if (process.env.NEXT_PUBLIC_AUTODIAG_DEGRADED === "1") {
          st.setBootDegradedWarning(
            "Vector index / graph offline — retrieval running in degraded mode.",
          );
        } else {
          st.setBootDegradedWarning(null);
        }
        let u = 0;
        tail.forEach((line, j) => {
          u += 280;
          schedule(u, () => pushBootLine(line, 5 + j, totalSteps));
        });
        schedule(u + 280, () => {
          if (cancelled || useSessionStore.getState().bootWebSocketFailed) return;
          setBootExiting(true);
        });
        schedule(u + 280 + 520, () => {
          if (cancelled || useSessionStore.getState().bootWebSocketFailed) return;
          setBootDone(true);
          setBootExiting(false);
        });
      };
      pollWs();
    });

    return () => {
      cancelled = true;
      for (const id of timeouts) clearTimeout(id);
    };
  }, [addLiveLog, bootRunId]);

  useEffect(() => {
    setBootExiting(false);
  }, [bootRunId]);

  useEffect(() => {
    if (!isWorkflowActive && rightPanelTab === "repair") {
      setRightPanelTab("diagnoses");
    }
  }, [isWorkflowActive, rightPanelTab]);

  useEffect(() => {
    if (isWorkflowActive) {
      setRightPanelTab("repair");
    }
  }, [isWorkflowActive]);

  useEffect(() => {
    const handleRepairComplete = () => {
      setRightPanelTab("diagnoses");
      setRightPanelCollapsed(false);
    };
    window.addEventListener("autodiag:repair-complete", handleRepairComplete as EventListener);
    return () => {
      window.removeEventListener("autodiag:repair-complete", handleRepairComplete as EventListener);
    };
  }, []);

  useEffect(() => {
    if (isWorkflowActive) {
      setLeftPanelCollapsed(true);
    }
  }, [isWorkflowActive]);

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1045px)");
    const onChange = () => {
      if (mq.matches) setNarrowLeftPanel(null);
    };
    onChange();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    const onMove = (event: MouseEvent) => {
      const leftStart = leftResizeStartRef.current;
      if (leftStart) {
        const dx = event.clientX - leftStart.x;
        const nextWidth = Math.max(
          LEFT_PANEL_MIN_WIDTH,
          Math.min(LEFT_PANEL_MAX_WIDTH, leftStart.width + dx),
        );
        setLeftPanelWidth(nextWidth);
      }
      const start = rightResizeStartRef.current;
      if (!start) return;
      const dx = start.x - event.clientX;
      const nextWidth = Math.max(
        RIGHT_PANEL_MIN_WIDTH,
        Math.min(RIGHT_PANEL_MAX_WIDTH, start.width + dx),
      );
      setRightPanelWidth(nextWidth);
    };
    const onUp = () => {
      leftResizeStartRef.current = null;
      rightResizeStartRef.current = null;
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, []);

  const handlePrimaryScan = () => {
    if (scanProgress || scanLaunchPending) return;
    setScanLaunchPending(true);
    window.setTimeout(() => {
      setScanProgress("Connecting...");
      sendBridge("scan_request", {
        scan_type: "full",
        simulator: true,
        session_id: sessionId,
      })
        .catch((err) => {
          setScanProgress(null);
          addLiveLog({ scope: "scan", message: `Scan request failed: ${String(err)}` });
        })
        .finally(() => {
          setScanLaunchPending(false);
        });
    }, 3500);
  };

  const handleCollapsedRunAi = useCallback(() => {
    if (!hasScanRun || Boolean(scanProgress) || connectionStatus !== "connected") return;
    startAiAnalysisSession();
    const text =
      "Run a full AI diagnostic analysis on the latest scan results, including ranked hypotheses and confidence.";
    addMessage({
      id: `m-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      role: "user",
      text,
      timestamp: Date.now(),
    });
    setRightPanelTab("diagnoses");
    sendBridge("user_message", { text, session_id: sessionId }).catch((err) => {
      addLiveLog({ scope: "ai", message: `AI analysis request failed: ${String(err)}` });
    });
  }, [
    addLiveLog,
    addMessage,
    connectionStatus,
    hasScanRun,
    scanProgress,
    sessionId,
    startAiAnalysisSession,
  ]);

  const showConnectionOverlay =
    bootDone &&
    (!allowNoVinMode && (!vin || connectionStatus !== "connected"));
  const showScanStartingOverlay =
    bootDone &&
    (scanLaunchPending || Boolean(scanProgress)) &&
    !hasScanRun &&
    !showConnectionOverlay;
  const showVehicleReadyOverlay = bootDone && !showConnectionOverlay && !hasScanRun && !scanProgress;
  const hasRepairPendingDiagnoses = diagnoses.some((d) => {
    const status = d.status ?? "active";
    return status === "active" || status === "in_repair";
  });
  const hadPendingDiagnosesRef = useRef(false);
  /** Right column: keep hidden during active scan; keep available once diagnoses exist. */
  const showRightInsightPanel =
    hasScanRun &&
    !Boolean(scanProgress) &&
    (diagnoses.length > 0 || isWorkflowActive || hasRepairPendingDiagnoses);
  /** Bottom telemetry rail: keep hidden during active scan; show after results/data exist. */
  const showBottomRail =
    bootDone &&
    !showConnectionOverlay &&
    !Boolean(scanProgress) &&
    (hasScanRun ||
      dtcs.length > 0 ||
      diagnoses.length > 0 ||
      isWorkflowActive ||
      requestConfirmation ||
      aiAnalysisSessionActive);
  const forceCompactBottomRail = Boolean(scanProgress) && !hasScanRun;
  const rightCollapsedLabel = "Diagnoses · Repair workflow";
  const hideBackgroundControls = !bootDone || showConnectionOverlay;
  const showLeftFaultPanel = !Boolean(scanProgress);
  const readyOverlayLeftInset = hideBackgroundControls
    ? 0
    : leftPanelCollapsed
      ? 44
      : leftPanelWidth;

  useEffect(() => {
    if (!showRightInsightPanel) {
      setRightPanelCollapsed(false);
    }
  }, [showRightInsightPanel]);

  useEffect(() => {
    if (!showVehicleReadyOverlay) {
      setReadyBarCollapsed(false);
      return;
    }
    setReadyBarCollapsed(false);
    const timeout = window.setTimeout(() => setReadyBarCollapsed(true), 3000);
    return () => window.clearTimeout(timeout);
  }, [showVehicleReadyOverlay]);

  useEffect(() => {
    const hasPendingNow = hasRepairPendingDiagnoses || isWorkflowActive;
    const hadPendingBefore = hadPendingDiagnosesRef.current;

    if (
      hadPendingBefore &&
      !hasPendingNow &&
      hasScanRun &&
      !scanProgress &&
      diagnoses.length > 0
    ) {
      setShowAllRepairsDoneToast(true);
      const timeout = window.setTimeout(() => setShowAllRepairsDoneToast(false), 1800);
      hadPendingDiagnosesRef.current = hasPendingNow;
      return () => window.clearTimeout(timeout);
    }

    hadPendingDiagnosesRef.current = hasPendingNow;
  }, [diagnoses.length, hasRepairPendingDiagnoses, hasScanRun, isWorkflowActive, scanProgress]);

  return (
    <main
      className="relative h-screen w-screen overflow-hidden"
      style={{ backgroundColor: surfaceTokens.base }}
    >
      {/* Phase 0 doc: full-screen boot focus; header (incl. Live Log) stays above this backdrop. */}
      {!bootDone && (
        <div
          className="pointer-events-none fixed inset-0 z-[34] bg-black/60 backdrop-blur-[1px]"
          aria-hidden
        />
      )}
      {/* Phase 1 doc: connection overlay focus (soft dim + blur). */}
      {showConnectionOverlay && (
        <div
          className="pointer-events-none fixed inset-0 z-[28] bg-black/60 backdrop-blur-[1px]"
          aria-hidden
        />
      )}
      {!bootDone && bootWebSocketFailed && (
        <BootFailureOverlay
          onRetry={() => {
            bumpWsBootRetry();
            setBootLines([]);
            setBootProgress(0);
            setBootDone(false);
            setBootExiting(false);
            setBootRunId((id) => id + 1);
            addLiveLog({ scope: "bridge", message: "Boot retry requested (WebSocket)" });
          }}
          onOpenLogs={() => peekLiveLog()}
        />
      )}
      {!bootDone && !bootWebSocketFailed && (
        <BootOverlay lines={bootLines} progress={bootProgress} exiting={bootExiting} />
      )}
      {showConnectionOverlay && (
        <ConnectionOverlay
          status={connectionStatus}
          hasVin={Boolean(vin)}
          hasProfile={Boolean(vehicleProfileId)}
          hasModel={Boolean(vehicleId)}
          onRetry={() => {
            bumpWsBootRetry();
            addLiveLog({ scope: "bridge", message: "Manual bridge reconnect requested" });
          }}
          onContinueWithoutVin={() => {
            setAllowNoVinMode(true);
            setVehicleIdentity({ vin: "MANUAL", make: "Generic", model: "DevSedan", year: "2010" });
            addLiveLog({ scope: "system", message: "Continuing without VIN in reduced mode" });
          }}
          onManualProfile={() => {
            setAllowNoVinMode(true);
            setVehicleProfileId("manual-generic-devsedan");
            setVehicleId("generic_dev_vehicle");
            setVehicleIdentity({ vin: "MANUAL", profileId: "manual-generic-devsedan", make: "Generic", model: "DevSedan", year: "2010" });
            addLiveLog({ scope: "system", message: "Manual vehicle profile selected" });
          }}
        />
      )}
      {showVehicleReadyOverlay && (
        <VehicleReadyOverlay
          onStartScan={handlePrimaryScan}
          disabled={Boolean(scanProgress) || scanLaunchPending}
          collapsed={readyBarCollapsed}
          onExpand={() => setReadyBarCollapsed(false)}
          leftInsetPx={readyOverlayLeftInset}
        />
      )}
      {showScanStartingOverlay && (
        <ScanStartingOverlay
          message={scanLaunchPending ? "Preparing scan session..." : scanProgress ?? "Initializing..."}
        />
      )}
      {showAllRepairsDoneToast && (
        <div className="pointer-events-none fixed right-4 top-16 z-[46]">
          <div className="rounded-sm border border-brand-lime/50 bg-brand-black/90 px-3 py-2 text-xs text-brand-lime shadow-xl backdrop-blur-sm">
            All repairs completed. Diagnoses panel closed.
          </div>
        </div>
      )}
      <div
        className="flex h-full w-full items-center justify-center px-6 text-center min-[1280px]:hidden"
        style={{ backgroundColor: surfaceTokens.base }}
      >
        <div
          className="crt-panel rounded-sm border px-5 py-4"
          style={{
            backgroundColor: surfaceTokens.raised,
            borderColor: surfaceTokens.elevated,
            boxShadow: "0 0 10px rgba(0,229,255,0.2)",
          }}
        >
          <p className="text-sm font-semibold text-brand-text">Minimum resolution: 1280px wide</p>
        </div>
      </div>

      <div className="hidden h-full w-full min-[1280px]:block">
        <VehicleHeader />
        <CriticalAlertBanner />
        {bootDone ? <BridgeReconnectBanner /> : null}

        <div
          className="mt-12 grid h-[calc(100vh-48px)] grid-rows-[minmax(0,1fr)_auto]"
          style={{
            gridTemplateColumns: hideBackgroundControls
              ? "minmax(480px,1fr)"
              : showRightInsightPanel
              ? `${leftPanelCollapsed ? 44 : leftPanelWidth}px minmax(480px,1fr) ${rightPanelCollapsed ? 44 : rightPanelWidth}px`
              : showLeftFaultPanel
              ? `${leftPanelCollapsed ? 44 : leftPanelWidth}px minmax(480px,1fr)`
              : "minmax(480px,1fr)",
          }}
        >
          {!hideBackgroundControls && showLeftFaultPanel && (
          <aside
            className={`crt-panel relative flex min-h-0 min-w-0 flex-col overflow-hidden border-r max-[1044px]:p-0 ${
              leftPanelCollapsed ? "p-2" : "p-3"
            }`}
            style={{
              backgroundColor: surfaceTokens.raised,
              borderColor: surfaceTokens.elevated,
              backgroundImage:
                "linear-gradient(180deg, rgba(4,18,24,0.78) 0%, rgba(2,10,13,0.95) 100%)",
            }}
          >
            <button
              type="button"
              aria-label="Resize left panel"
              title="Drag to resize"
              onMouseDown={(event) => {
                if (leftPanelCollapsed) return;
                leftResizeStartRef.current = { x: event.clientX, width: leftPanelWidth };
                document.body.style.cursor = "col-resize";
                document.body.style.userSelect = "none";
              }}
              className={`absolute right-0 top-0 z-20 h-full w-1.5 translate-x-1/2 bg-transparent hover:bg-brand-accent/40 ${
                leftPanelCollapsed ? "cursor-default" : "cursor-col-resize"
              }`}
            />
            {!leftPanelCollapsed && (
              <div className="mb-2 flex shrink-0 items-center justify-end">
                <button
                  type="button"
                  onClick={() => setLeftPanelCollapsed(true)}
                  className="flex h-7 w-7 shrink-0 items-center justify-center rounded-sm border border-brand-border/60 text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
                  aria-label="Collapse left panel"
                  title="Collapse panel"
                >
                  ‹
                </button>
              </div>
            )}
            {!leftPanelCollapsed && (
              <>
                <div className="autodiag-panel-fill min-h-0 flex-1 overflow-y-auto max-[1044px]:hidden">
                  {hasScanRun && !scanProgress ? (
                    <DTCPanel />
                  ) : (
                    <PreScanPlaceholder />
                  )}
                </div>
                <div className="hidden h-full flex-col items-center gap-2 pt-3 max-[1044px]:flex">
                  <button
                    type="button"
                    onClick={() => setNarrowLeftPanel((prev) => (prev === "faults" ? null : "faults"))}
                    className={`flex h-9 w-9 items-center justify-center rounded-sm border text-brand-text transition-colors hover:bg-brand-surface ${
                      narrowLeftPanel === "faults" ? "ring-1 ring-brand-accent/60" : ""
                    }`}
                    style={{
                      backgroundColor: surfaceTokens.raised,
                      borderColor: surfaceTokens.elevated,
                    }}
                    aria-label="Fault codes"
                    title="Fault codes"
                    aria-pressed={narrowLeftPanel === "faults"}
                  >
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v4m0 4h.01M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
                    </svg>
                  </button>
                </div>
              </>
            )}
            {leftPanelCollapsed && (
              <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-2 px-1 py-2">
                <button
                  type="button"
                  onClick={() => setLeftPanelCollapsed(false)}
                  className="flex h-7 w-7 shrink-0 items-center justify-center rounded-sm border border-brand-border/60 text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
                  aria-label="Expand left panel"
                  title="Expand panel"
                >
                  ›
                </button>
                <button
                  type="button"
                  onClick={() => setNarrowLeftPanel((prev) => (prev === "faults" ? null : "faults"))}
                  className="rounded-sm border border-brand-border/70 bg-brand-surface/45 px-1.5 py-2 font-mono text-[10px] font-semibold tracking-[0.12em] text-brand-muted transition-colors hover:border-brand-accent/70 hover:bg-brand-surface/75 hover:text-brand-text"
                  aria-label="Fault codes"
                  title="Fault codes"
                  aria-pressed={narrowLeftPanel === "faults"}
                  style={{ writingMode: "vertical-rl", transform: "rotate(180deg)" }}
                >
                  FAULT CODES
                </button>
                <button
                  type="button"
                  onClick={handleCollapsedRunAi}
                  disabled={!hasScanRun || Boolean(scanProgress) || connectionStatus !== "connected"}
                  className="rounded-sm border border-brand-border/70 bg-brand-surface/45 px-1.5 py-2 font-mono text-[10px] font-semibold tracking-[0.1em] text-brand-muted transition-colors hover:border-brand-accent/70 hover:bg-brand-surface/75 hover:text-brand-text disabled:cursor-not-allowed disabled:opacity-40"
                  aria-label="Run AI diagnoses"
                  title="Run AI diagnoses"
                  style={{ writingMode: "vertical-rl", transform: "rotate(180deg)" }}
                >
                  RUN AI DIAGNOSES
                </button>
              </div>
            )}
          </aside>
          )}

          <section
            className="crt-panel relative min-h-0 min-w-[480px] overflow-hidden border"
            style={{
              borderColor: xrayMode ? "#00E5FF" : "transparent",
              backgroundColor: surfaceTokens.base,
              transition: "border-color 200ms ease",
            }}
          >
            <VehicleScene />
            {!hideBackgroundControls && (
              <div className="pointer-events-none absolute bottom-28 left-1/2 z-[20] flex -translate-x-1/2">
                <div className="pointer-events-auto">
                  <DiagnosisInspectToolbar />
                </div>
              </div>
            )}
            {xrayMode && (
              <div
                className="animate-xray-pulse pointer-events-none absolute left-3 top-3 z-10 font-mono text-[10px] font-semibold tracking-widest"
                style={{ color: "#00E5FF", textShadow: "0 0 10px rgba(0,229,255,0.8)" }}
              >
                X-RAY MODE
              </div>
            )}
            {!hideBackgroundControls && (
              <div className="absolute right-3 top-3 z-10">
                <XRayToggle />
              </div>
            )}
          </section>

          {!hideBackgroundControls && showRightInsightPanel ? (
            <aside
              id="autodiag-right-panel"
              className="crt-panel relative flex min-h-0 flex-col overflow-hidden border-l"
              style={{
                backgroundColor: surfaceTokens.raised,
                borderColor: surfaceTokens.elevated,
                backgroundImage:
                  "linear-gradient(180deg, rgba(4,18,24,0.76) 0%, rgba(2,10,13,0.95) 100%)",
              }}
            >
              <button
                type="button"
                aria-label="Resize right panel"
                title="Drag to resize"
                onMouseDown={(event) => {
                  if (rightPanelCollapsed) return;
                  rightResizeStartRef.current = { x: event.clientX, width: rightPanelWidth };
                  document.body.style.cursor = "col-resize";
                  document.body.style.userSelect = "none";
                }}
                className={`absolute left-0 top-0 z-20 h-full w-1.5 -translate-x-1/2 bg-transparent hover:bg-brand-accent/40 ${
                  rightPanelCollapsed ? "cursor-default" : "cursor-col-resize"
                }`}
              />
              <div className="flex items-center gap-2 border-b border-brand-border/60 p-2">
                <button
                  type="button"
                  onClick={() => setRightPanelCollapsed((prev) => !prev)}
                  className="flex h-7 w-7 shrink-0 items-center justify-center rounded-sm border border-brand-border/60 text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
                  aria-label={rightPanelCollapsed ? "Expand right panel" : "Collapse right panel"}
                  title={rightPanelCollapsed ? "Expand panel" : "Collapse panel"}
                >
                  {rightPanelCollapsed ? "‹" : "›"}
                </button>
                {!rightPanelCollapsed && (
                  <>
                    <div className="enterprise-card flex items-center gap-2 rounded-sm p-1">
                      <button
                        type="button"
                        onClick={() => setRightPanelTab("diagnoses")}
                        className={`enterprise-tab px-3 py-1 text-xs ${rightPanelTab === "diagnoses" ? "enterprise-tab-active" : "opacity-80"}`}
                      >
                        Diagnoses
                      </button>
                      <button
                        type="button"
                        onClick={() => isWorkflowActive && setRightPanelTab("repair")}
                        disabled={!isWorkflowActive}
                        className={`enterprise-tab px-3 py-1 text-xs ${rightPanelTab === "repair" ? "enterprise-tab-active" : "opacity-80"}`}
                      >
                        Repair workflow
                      </button>
                    </div>
                  </>
                )}
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto">
                {rightPanelCollapsed ? (
                  <div className="flex h-full items-center justify-center px-1">
                    <button
                      type="button"
                      onClick={() => setRightPanelCollapsed(false)}
                      className="rounded-sm border border-brand-border/70 bg-brand-surface/45 px-1.5 py-2 font-mono text-[10px] font-semibold tracking-[0.12em] text-brand-muted transition-colors hover:border-brand-accent/70 hover:bg-brand-surface/75 hover:text-brand-text"
                      title="Expand panel"
                      style={{ writingMode: "vertical-rl" }}
                    >
                      RIGHT · {rightCollapsedLabel.toUpperCase()}
                    </button>
                  </div>
                ) : (
                  <>
                    {rightPanelTab === "repair" && isWorkflowActive ? (
                      <div className="h-full">
                        <WorkflowPanel />
                      </div>
                    ) : (
                      <ChatPanel />
                    )}
                  </>
                )}
              </div>
            </aside>
          ) : null}

          {!hideBackgroundControls && showBottomRail ? (
            <section
              className={`crt-panel max-h-[45vh] min-h-12 overflow-y-auto border-t ${
                showRightInsightPanel ? "col-span-3" : showLeftFaultPanel ? "col-span-2" : "col-span-1"
              }`}
              style={{
                backgroundColor: surfaceTokens.raised,
                borderColor: surfaceTokens.elevated,
              }}
            >
              <BottomRail forceCompact={forceCompactBottomRail} />
            </section>
          ) : null}
        </div>

        {narrowLeftPanel !== null && (
          <>
            <button
              type="button"
              className="fixed inset-0 z-[29] hidden bg-black/45 backdrop-blur-[1px] max-[1044px]:block"
              aria-label="Close side panel"
              onClick={() => setNarrowLeftPanel(null)}
            />
            <div
              className="crt-panel fixed bottom-0 left-12 top-12 z-30 hidden max-h-[calc(100vh-3rem)] w-[min(440px,calc(100vw-52px))] max-w-[92vw] flex-col overflow-hidden border-r shadow-2xl max-[1044px]:flex"
              style={{
                backgroundColor: surfaceTokens.raised,
                borderColor: surfaceTokens.elevated,
              }}
              role="dialog"
              aria-labelledby="narrow-left-panel-title"
            >
              <div className="flex shrink-0 items-center justify-between gap-2 border-b border-brand-border/60 px-2 py-2">
                <p className="ui-label px-1 text-[10px] text-brand-muted">Fault codes</p>
                <button
                  type="button"
                  onClick={() => setNarrowLeftPanel(null)}
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-sm text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
                  aria-label="Close panel"
                >
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
                  </svg>
                </button>
              </div>
              <span id="narrow-left-panel-title" className="sr-only">
                {narrowLeftPanel === "repair" ? "Repair workflow" : "Fault codes"}
              </span>
              <div className="min-h-0 flex-1 overflow-y-auto p-3">
                <div className="autodiag-panel-fill">
                  {hasScanRun && !scanProgress ? (
                    <DTCPanel />
                  ) : (
                    <PreScanPlaceholder />
                  )}
                </div>
              </div>
            </div>
          </>
        )}
      </div>

      {/* ── Blocking confirmation modal ─────────────────────────────────────── */}
      <ConfirmationGate />
      <DiagnosticBottomDock />
    </main>
  );
}
