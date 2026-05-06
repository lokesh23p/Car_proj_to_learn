"use client";

import { useCallback, useEffect, useRef } from "react";
import { useSceneStore, type HighlightSeverity } from "@/store/sceneStore";
import {
  useSessionStore,
  type ConfirmationAlternative,
  type DetectedDTC,
  type Diagnosis,
  type DiagnosisStatus,
  type RepairStep,
} from "@/store/sessionStore";
import {
  useTelemetryStore,
  type CriticalSensorAlert,
  type PidReading,
  type RulEstimate,
  type RulTrend,
} from "@/store/telemetryStore";
import { visibleRulEstimates } from "@/components/twin/rulOverlay";

const WS_URL = process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8765/ws";
const INITIAL_BACKOFF_MS = 500;
const MAX_BACKOFF_MS = 30_000;
const REQUEST_TIMEOUT_MS = 30_000;

/** Before first successful socket open, fail boot after this many closed/dead attempts. */
const BOOT_WS_FAILURE_THRESHOLD = 3;
/** Mid-session reconnect UX: show fatal modal after this many loss/retry cycles without a stable open. */
const MID_SESSION_RECONNECT_MAX = 5;

interface JsonRpcRequest {
  jsonrpc: "2.0";
  method: string;
  params: Record<string, unknown>;
  id: number;
}

export interface JsonRpcResponse {
  jsonrpc: "2.0";
  result?: Record<string, unknown>;
  error?: { code: number; message: string; data?: unknown };
  id: number | string | null;
}

// Module-level singleton — there is exactly one bridge socket per browser tab.
let socket: WebSocket | null = null;
let idCounter = 0;
const pending = new Map<number, (resp: JsonRpcResponse) => void>();

function nextId(): number {
  idCounter += 1;
  return idCounter;
}

function normalizeDtc(input: unknown): DetectedDTC | null {
  if (!input || typeof input !== "object") return null;
  const src = input as Record<string, unknown>;
  const code = String(src.code ?? "").trim().toUpperCase();
  if (!code) return null;

  const severityRaw = String(src.severity ?? "").toLowerCase();
  const severity: DetectedDTC["severity"] =
    severityRaw === "critical" || severityRaw === "high" || severityRaw === "low"
      ? severityRaw
      : "medium";

  const statusRaw = String(src.status ?? "").toLowerCase();
  const status: DetectedDTC["status"] =
    statusRaw === "pending" || statusRaw === "permanent" ? statusRaw : "stored";

  const affectedPartUids = Array.isArray(src.affectedPartUids)
    ? src.affectedPartUids.filter((v): v is string => typeof v === "string")
    : Array.isArray(src.affected_part_uids)
      ? src.affected_part_uids.filter((v): v is string => typeof v === "string")
      : [];

  return {
    code,
    description: String(src.description ?? ""),
    severity,
    status,
    affectedPartUids,
  };
}

function normalizeDtcList(input: unknown): DetectedDTC[] {
  if (!Array.isArray(input)) return [];
  const out: DetectedDTC[] = [];
  for (const item of input) {
    const dtc = normalizeDtc(item);
    if (dtc) out.push(dtc);
  }
  return out;
}

function normalizeRulEstimate(input: unknown): RulEstimate | null {
  if (!input || typeof input !== "object") return null;
  const src = input as Record<string, unknown>;
  const partUid = String(src.part_uid ?? src.partUid ?? "").trim();
  if (!partUid) return null;
  const trend = String(src.degradation_trend ?? src.degradationTrend ?? "insufficient_data");
  const degradationTrend: RulTrend =
    trend === "stable" || trend === "degrading" || trend === "critical"
      ? trend
      : "insufficient_data";

  return {
    partUid,
    component: String(src.component ?? ""),
    subsystem: String(src.subsystem ?? ""),
    healthScore: Number(src.health_score ?? src.healthScore ?? 1),
    rulHours: Number(src.rul_hours ?? src.rulHours ?? 0),
    confidence: Number(src.confidence ?? 0),
    degradationTrend,
    nextServiceRecommendation: String(
      src.next_service_recommendation ?? src.nextServiceRecommendation ?? "",
    ),
    model: String(src.model ?? ""),
  };
}

function normalizeRulEstimates(input: unknown): RulEstimate[] {
  if (!Array.isArray(input)) return [];
  const out: RulEstimate[] = [];
  for (const item of input) {
    const estimate = normalizeRulEstimate(item);
    if (estimate) out.push(estimate);
  }
  return out;
}

function normalizeCriticalSensorAlert(input: unknown): CriticalSensorAlert | null {
  if (!input || typeof input !== "object") return null;
  const src = input as Record<string, unknown>;
  const pid = String(src.pid ?? src.id ?? "").trim();
  if (!pid) return null;
  const sensorName = String(src.sensor_name ?? src.sensorName ?? pid).trim();
  const value = Number(src.value);
  const limit = Number(src.threshold ?? src.limit);
  if (!Number.isFinite(value) || !Number.isFinite(limit)) return null;

  return {
    id: String(src.id ?? pid),
    pid,
    sensorName,
    value,
    unit: String(src.unit ?? ""),
    limit,
    band: typeof src.band === "string" ? src.band : undefined,
    timestamp: Number(src.timestamp ?? Date.now() / 1000),
  };
}

function normalizeCriticalSensorAlerts(input: unknown): CriticalSensorAlert[] {
  if (!Array.isArray(input)) return [];
  const out: CriticalSensorAlert[] = [];
  for (const item of input) {
    const alert = normalizeCriticalSensorAlert(item);
    if (alert) out.push(alert);
  }
  return out;
}

function normalizeVehicleIdentity(input: unknown): Parameters<
  ReturnType<typeof useSessionStore.getState>["setVehicleIdentity"]
>[0] | null {
  if (!input || typeof input !== "object") return null;
  const src = input as Record<string, unknown>;
  const profileId = src.vehicle_profile_id ?? src.vehicleProfileId ?? src.vehicle_id ?? src.vehicleId;
  const year = src.year ?? src.decoded_year ?? src.decodedYear;
  return {
    vin: typeof src.vin === "string" ? src.vin : undefined,
    profileId: typeof profileId === "string" ? profileId : undefined,
    make: typeof src.make === "string" ? src.make : undefined,
    model: typeof src.model === "string" ? src.model : undefined,
    year:
      typeof year === "string" || typeof year === "number"
        ? year
        : undefined,
    mileage:
      typeof src.mileage === "string" || typeof src.mileage === "number"
        ? src.mileage
        : typeof src.odometer === "string" || typeof src.odometer === "number"
          ? src.odometer
          : undefined,
  };
}

/**
 * Send a JSON-RPC 2.0 request over the active bridge socket.
 * Resolves with the matching response or rejects on timeout / disconnect.
 */
export function sendBridge(
  method: string,
  params: Record<string, unknown> = {},
): Promise<JsonRpcResponse> {
  return new Promise((resolve, reject) => {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      reject(new Error("[bridge] not connected"));
      return;
    }
    const id = nextId();
    pending.set(id, resolve);
    const req: JsonRpcRequest = { jsonrpc: "2.0", method, params, id };
    useSessionStore.getState().addLiveLog({
      scope: "bridge",
      message: `Request: ${method}`,
    });
    socket.send(JSON.stringify(req));
    setTimeout(() => {
      if (pending.has(id)) {
        pending.delete(id);
        useSessionStore.getState().addLiveLog({
          scope: "bridge",
          message: `Timeout: ${method}`,
        });
        reject(new Error(`[bridge] request ${id} (${method}) timed out`));
      }
    }, REQUEST_TIMEOUT_MS);
  });
}

/**
 * useBridge — owns the WebSocket lifecycle for the bridge.
 * Mount once near the root of the tree (BridgeProvider). Multiple mounts
 * are safe but wasteful; the singleton socket lives at module scope.
 */
export function useBridge(): void {
  const setStatus = useSessionStore((s) => s.setConnectionStatus);
  const addMessage = useSessionStore((s) => s.addMessage);
  const setDiagnoses = useSessionStore((s) => s.setDiagnoses);
  const addDtc = useSessionStore((s) => s.addDtc);
  const setDtcs = useSessionStore((s) => s.setDtcs);
  const beginScan = useSessionStore((s) => s.beginScan);
  const setScanProgress = useSessionStore((s) => s.setScanProgress);
  const setRequestConfirmation = useSessionStore((s) => s.setRequestConfirmation);
  const setEscalationStatus = useSessionStore((s) => s.setEscalationStatus);
  const setHasScanRun = useSessionStore((s) => s.setHasScanRun);
  const setWorkflow = useSessionStore((s) => s.setWorkflow);
  const setWorkflowDiagnosisId = useSessionStore((s) => s.setWorkflowDiagnosisId);
  const updateDiagnosisStatus = useSessionStore((s) => s.updateDiagnosisStatus);
  const setVehicleIdentity = useSessionStore((s) => s.setVehicleIdentity);
  const queueCommand = useSceneStore((s) => s.queueCommand);
  const highlightParts = useSceneStore((s) => s.highlightParts);
  const setPid = useTelemetryStore((s) => s.setPid);
  const setPidValues = useTelemetryStore((s) => s.setPidValues);
  const setAnomalyFlags = useTelemetryStore((s) => s.setAnomalyFlags);
  const setCriticalAlerts = useTelemetryStore((s) => s.setCriticalAlerts);
  const setRulEstimates = useTelemetryStore((s) => s.setRulEstimates);
  const addAnomaly = useTelemetryStore((s) => s.addAnomaly);
  const autoStartRef = useRef<{ inFlightDiagnosisId: string | null; startedDiagnosisId: string | null }>({
    inFlightDiagnosisId: null,
    startedDiagnosisId: null,
  });

  const backoffRef = useRef(INITIAL_BACKOFF_MS);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const wsBootRetryToken = useSessionStore((s) => s.wsBootRetryToken);
  /** True after the first successful `onopen` for this browser tab (survives reconnects). */
  const hasEverOpenedSessionRef = useRef(false);
  /** Failed TCP/handshake attempts before the very first successful bridge open. */
  const bootFailureCountRef = useRef(0);

  const applyAiResponse = useCallback(
    (params: Record<string, unknown>) => {
      const msgId = `m-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      addMessage({
        id: msgId,
        role: "assistant",
        text: String(params.text ?? ""),
        timestamp: Date.now(),
        confidence:
          typeof params.confidence === "number" ? params.confidence : undefined,
        citations: Array.isArray(params.citations)
          ? (params.citations as string[])
          : undefined,
      });
      if (Array.isArray(params.diagnoses) && params.diagnoses.length > 0) {
        const incoming = params.diagnoses as Diagnosis[];
        // Preserve client-side status (resolved/in_repair/rejected) — the server
        // never serialises it, so a plain setDiagnoses would wipe it on every
        // ai_response that arrives during a repair workflow.
        const current = useSessionStore.getState().diagnoses;
        const merged = incoming.map((d) => {
          const prev = current.find((e) => e.id === d.id);
          return prev?.status ? { ...d, status: prev.status } : d;
        });
        setDiagnoses(merged);
        const primary = incoming[0];
        const uids =
          primary.affectedPartUids ??
          (primary.rootCausePartUid ? [primary.rootCausePartUid] : []);
        if (uids.length > 0) {
          highlightParts(uids, primary.safetyCritical ? "critical" : "warning");
        }

        const session = useSessionStore.getState();
        const topConfidence = Number(primary.confidence ?? 0);
        const isHighConfidence = topConfidence >= 0.85;
        const isLowConfidence = topConfidence < 0.65;
        const canAutoStart =
          (isHighConfidence || isLowConfidence) &&
          !session.requestConfirmation && // 0.65–0.85 must go through the human gate
          !session.isWorkflowActive &&
          primary.status !== "resolved" &&
          primary.status !== "in_repair";

        if (
          canAutoStart &&
          primary.id &&
          autoStartRef.current.inFlightDiagnosisId !== primary.id &&
          autoStartRef.current.startedDiagnosisId !== primary.id
        ) {
          autoStartRef.current.inFlightDiagnosisId = primary.id;
          sendBridge("start_repair_workflow", {
            diagnosis_id: primary.id,
            session_id: session.sessionId,
            root_cause_part_uid: primary.rootCausePartUid,
          })
            .then((resp) => {
              const result = resp.result;
              if (result?.method === "start_repair_workflow" && result.started === true) {
                autoStartRef.current.startedDiagnosisId = primary.id;
              }
            })
            .catch((err) => {
              console.warn("[bridge] auto-start repair workflow failed:", err);
            })
            .finally(() => {
              if (autoStartRef.current.inFlightDiagnosisId === primary.id) {
                autoStartRef.current.inFlightDiagnosisId = null;
              }
            });
        }
      }
    },
    [addMessage, setDiagnoses, highlightParts],
  );

  const queueSceneCommand = useCallback(
    (cmd: Record<string, unknown>) => {
      const method = cmd.method;
      const params = cmd.params;
      if (typeof method !== "string" || !params || typeof params !== "object") return;
      const p = params as Record<string, unknown>;

      if (method === "highlight_parts") {
        const partUids = Array.isArray(p.part_uids) ? (p.part_uids as string[]) : [];
        const severity = (p.severity as HighlightSeverity) ?? "info";
        const pulseSpeed = typeof p.pulse_speed === "number" ? p.pulse_speed : 1.0;
        queueCommand({
          method: "highlight_parts",
          params: { part_uids: partUids, severity, pulse_speed: pulseSpeed },
        });
        return;
      }

      if (method === "focus_part") {
        const forceCamera = p.force_camera === true;
        const multiHypothesis =
          useSessionStore.getState().diagnoses.length > 1 && !forceCamera;
        if (multiHypothesis) {
          useSessionStore.getState().addLiveLog({
            scope: "ai",
            message:
              "Camera motion withheld — multiple diagnoses active. Select a highlighted part, then use Focus / Explode.",
          });
          return;
        }
        const partUid = typeof p.part_uid === "string" ? p.part_uid : "";
        if (!partUid) return;
        const zoomLevel = typeof p.zoom_level === "number" ? p.zoom_level : 1.0;
        const animate = typeof p.animate === "boolean" ? p.animate : true;
        queueCommand({
          method: "focus_part",
          params: { part_uid: partUid, zoom_level: zoomLevel, animate },
        });
        return;
      }

      if (method === "explode_to_part") {
        const forceCamera = p.force_camera === true;
        if (useSessionStore.getState().diagnoses.length > 1 && !forceCamera) {
          useSessionStore.getState().addLiveLog({
            scope: "ai",
            message:
              "Exploded view withheld — multiple diagnoses active. Focus a part first, then explode.",
          });
          return;
        }
        const target = typeof p.target_part_uid === "string" ? p.target_part_uid : "";
        if (!target) return;
        const upTo = typeof p.up_to_step === "number" ? p.up_to_step : 0;
        queueCommand({
          method: "explode_to_part",
          params: { target_part_uid: target, up_to_step: upTo },
        });
        return;
      }

      if (method === "clear_highlights") {
        queueCommand({ method: "clear_highlights", params: {} });
      }

      if (method === "show_rul_overlay") {
        const estimates = normalizeRulEstimates(p.estimates);
        setRulEstimates(estimates);
        queueCommand({
          method: "show_rul_overlay",
          params: {
            estimates: visibleRulEstimates(estimates).map((estimate) => ({
              partUid: estimate.partUid,
              healthScore: estimate.healthScore,
              confidence: estimate.confidence,
            })),
          },
        });
      }
    },
    [queueCommand, setRulEstimates],
  );

  const handleIncoming = useCallback(
    (raw: string) => {
      let data: Record<string, unknown>;
      try {
        data = JSON.parse(raw);
      } catch (e) {
        console.error("[bridge] failed to parse frame", e);
        return;
      }

      // Branch 1 — JSON-RPC response to one of our requests.
      if (typeof data.id === "number" && pending.has(data.id)) {
        const result = (data.result ?? {}) as Record<string, unknown>;
        const resultMethod = typeof result.method === "string" ? result.method : null;
        useSessionStore.getState().addLiveLog({
          scope: "bridge",
          message: `Response: ${resultMethod ?? "rpc_result"}`,
        });

        // AI responses and 3D commands are delivered as server-push notifications
        // via the event bus (ai_response, highlight_parts, focus_part, etc.).
        // Branch 1 only needs to handle scan-specific bookkeeping that isn't
        // covered by server-push, i.e. clearing the progress spinner.
        if (resultMethod === "scan_request") {
          setScanProgress(null);
          const vehicle = normalizeVehicleIdentity(result.vehicle);
          if (vehicle) setVehicleIdentity(vehicle);
          const setVehicle = normalizeVehicleIdentity(result.set_vehicle);
          if (setVehicle) setVehicleIdentity(setVehicle);
        }

        const resolver = pending.get(data.id)!;
        pending.delete(data.id);
        resolver(data as unknown as JsonRpcResponse);
        return;
      }

      // Branch 2 — server-pushed BE→Client method call.
      const method = data.method as string | undefined;
      const params = (data.params ?? {}) as Record<string, unknown>;
      if (!method) return;

      switch (method) {
        case "highlight_parts": {
          const partUids = (params.part_uids as string[]) ?? [];
          const severity = (params.severity as HighlightSeverity) ?? "info";
          const pulseSpeed = (params.pulse_speed as number) ?? 1.0;
          queueCommand({
            method: "highlight_parts",
            params: { part_uids: partUids, severity, pulse_speed: pulseSpeed },
          });
          break;
        }
        case "focus_part": {
          queueSceneCommand({
            method: "focus_part",
            params: {
              part_uid: (params.part_uid as string) ?? "",
              zoom_level: (params.zoom_level as number) ?? 1.0,
              animate: (params.animate as boolean) ?? true,
              force_camera: params.force_camera === true,
            },
          });
          break;
        }
        case "explode_to_part": {
          queueSceneCommand({
            method: "explode_to_part",
            params: {
              target_part_uid: (params.target_part_uid as string) ?? "",
              up_to_step: (params.up_to_step as number) ?? 0,
              force_camera: params.force_camera === true,
            },
          });
          break;
        }
        case "clear_highlights": {
          queueCommand({ method: "clear_highlights", params: {} });
          break;
        }
        case "show_rul_overlay": {
          const estimates = normalizeRulEstimates(params.estimates);
          setRulEstimates(estimates);
          queueCommand({
            method: "show_rul_overlay",
            params: {
              estimates: visibleRulEstimates(estimates).map((estimate) => ({
                partUid: estimate.partUid,
                healthScore: estimate.healthScore,
                confidence: estimate.confidence,
              })),
            },
          });
          break;
        }
        case "ai_response": {
          useSessionStore.getState().addLiveLog({
            scope: "ai",
            message: "AI analysis updated",
          });
          applyAiResponse(params);
          break;
        }
        case "dtc_detected": {
          const dtc = normalizeDtc(params);
          if (dtc) addDtc(dtc);
          setHasScanRun(true);
          break;
        }
        case "scan_complete": {
          useSessionStore.getState().addLiveLog({
            scope: "scan",
            message: "Scan complete event received",
          });
          setScanProgress(null);
          setHasScanRun(true);
          const vehicle = normalizeVehicleIdentity(params.vehicle);
          if (vehicle) setVehicleIdentity(vehicle);
          setDtcs(normalizeDtcList(params.dtcs));
          const count = Array.isArray(params.dtcs) ? params.dtcs.length : 0;
          addMessage({
            id: `m-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            role: "system",
            text: count > 0
              ? `Scan complete — ${count} DTC${count !== 1 ? "s" : ""} detected`
              : "Scan complete — no fault codes found",
            timestamp: Date.now(),
          });
          break;
        }
        case "escalate_to_technician": {
          useSessionStore.getState().addLiveLog({
            scope: "safety",
            message: "Low-confidence escalation triggered",
          });
          const reason = String(params.reason ?? "Technician review required");
          setEscalationStatus(reason);
          addMessage({
            id: `m-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            role: "system",
            text: `Escalated: ${reason}`,
            timestamp: Date.now(),
          });
          break;
        }
        case "update_sensors": {
          if (Array.isArray(params.pids)) {
            setPidValues(params.pids as PidReading[]);
          }
          if (Array.isArray(params.anomaly_flags)) {
            setAnomalyFlags(params.anomaly_flags as string[]);
          }
          setCriticalAlerts(normalizeCriticalSensorAlerts(params.critical_alert_details));
          // Push a system chat message for each newly-critical PID
          if (Array.isArray(params.critical_alerts)) {
            for (const alert of params.critical_alerts as string[]) {
              addMessage({
                id: `m-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
                role: "system",
                text: `\u26a0 Anomaly detected: ${alert}`,
                timestamp: Date.now(),
              });
            }
          }
          break;
        }
        case "sensor_update": {
          if (params.pid) setPid(params as unknown as Parameters<typeof setPid>[0]);
          break;
        }
        case "anomaly_detected": {
          addAnomaly(params as unknown as Parameters<typeof addAnomaly>[0]);
          break;
        }
        case "scan_progress": {
          const status = String(params.status ?? "");
          useSessionStore.getState().addLiveLog({
            scope: "scan",
            message: `Scan step: ${status || "unknown"}`,
          });
          if (status === "Connecting...") {
            beginScan();
          }
          setScanProgress(status);
          break;
        }
        case "manual_ingested": {
          addMessage({
            id: `m-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            role: "system",
            text: `Ingested: ${String(params.filename ?? "unknown")}`,
            timestamp: Date.now(),
          });
          break;
        }
        case "start_workflow": {
          useSessionStore.getState().addLiveLog({
            scope: "workflow",
            message: "Repair workflow started",
          });
          const steps = Array.isArray(params.steps)
            ? (params.steps as RepairStep[])
            : [];
          const sequenceId =
            typeof params.sequence_id === "string" ? params.sequence_id : null;
          const activeStep =
            typeof params.active_step === "number" ? params.active_step : undefined;
          const diagnosisId =
            typeof params.diagnosis_id === "string" && params.diagnosis_id
              ? params.diagnosis_id
              : (useSessionStore.getState().diagnoses[0]?.id ?? null);
          if (steps.length > 0) {
            setWorkflow(steps, sequenceId, activeStep);
            if (diagnosisId) {
              setWorkflowDiagnosisId(diagnosisId);
              updateDiagnosisStatus(diagnosisId, "in_repair");
            }
          }
          break;
        }
        case "request_confirmation": {
          useSessionStore.getState().addLiveLog({
            scope: "safety",
            message: "Confidence gate confirmation requested",
          });
          setRequestConfirmation({
            requestId: String(params.request_id ?? ""),
            question: String(params.question ?? ""),
            alternatives: (params.alternatives as ConfirmationAlternative[]) ?? [],
          });
          break;
        }
        case "diagnosis_status_updated": {
          const diagId =
            typeof params.diagnosis_id === "string" ? params.diagnosis_id : null;
          const validStatuses: DiagnosisStatus[] = [
            "active",
            "in_repair",
            "resolved",
            "rejected",
          ];
          const rawStatus = params.status;
          const status = validStatuses.includes(rawStatus as DiagnosisStatus)
            ? (rawStatus as DiagnosisStatus)
            : null;
          if (diagId && status) updateDiagnosisStatus(diagId, status);
          break;
        }
        default:
          console.warn("[bridge] unknown server method", method, params);
      }
    },
    [
      queueCommand, highlightParts,
      addMessage, setDiagnoses, addDtc, setDtcs,
      beginScan,
      setScanProgress, setRequestConfirmation, setEscalationStatus,
      setHasScanRun,
      setWorkflow, setWorkflowDiagnosisId, updateDiagnosisStatus, setVehicleIdentity,
      setPid, setPidValues, setAnomalyFlags, setCriticalAlerts, setRulEstimates, addAnomaly,
      applyAiResponse,
      queueSceneCommand,
    ],
  );

  useEffect(() => {
    let cancelled = false;
    bootFailureCountRef.current = 0;

    const scheduleReconnect = () => {
      if (cancelled) return;
      const st = useSessionStore.getState();
      if (!hasEverOpenedSessionRef.current && st.bootWebSocketFailed) return;
      if (hasEverOpenedSessionRef.current && st.bridgeReconnectFatal) return;
      const base = backoffRef.current;
      const jitter = Math.random() * 250;
      const delay = Math.min(base + jitter, MAX_BACKOFF_MS);
      console.info(`[bridge] reconnecting in ${Math.round(delay)}ms`);
      reconnectTimer.current = setTimeout(connect, delay);
      backoffRef.current = Math.min(base * 2, MAX_BACKOFF_MS);
    };

    const registerDisconnectForUx = (openedForCurrentSocket: boolean) => {
      const st = useSessionStore.getState();

      if (!hasEverOpenedSessionRef.current) {
        if (!openedForCurrentSocket) {
          bootFailureCountRef.current += 1;
          st.addLiveLog({
            scope: "bridge",
            message: `WebSocket connect attempt failed (${bootFailureCountRef.current}/${BOOT_WS_FAILURE_THRESHOLD})`,
          });
          if (bootFailureCountRef.current >= BOOT_WS_FAILURE_THRESHOLD) {
            st.setBootWebSocketFailed(true);
            st.addLiveLog({
              scope: "bridge",
              message: "Boot failure: WebSocket unavailable after maximum retries",
            });
          }
        }
        return;
      }

      const next = Math.min(st.bridgeReconnectAttempt + 1, MID_SESSION_RECONNECT_MAX);
      st.setBridgeReconnectAttempt(next);
      st.addLiveLog({
        scope: "bridge",
        message:
          next >= MID_SESSION_RECONNECT_MAX
            ? `Connection lost — reconnect attempts exhausted (${MID_SESSION_RECONNECT_MAX}/${MID_SESSION_RECONNECT_MAX})`
            : `Connection lost — reconnect attempt ${next} of ${MID_SESSION_RECONNECT_MAX}`,
      });
      if (next >= MID_SESSION_RECONNECT_MAX) {
        st.setBridgeReconnectFatal(true);
      }
    };

    const connect = () => {
      if (cancelled) return;
      setStatus("connecting");
      useSessionStore.getState().addLiveLog({
        scope: "bridge",
        message: "Connecting to backend bridge",
      });
      let ws: WebSocket;
      let openedForCurrentSocket = false;
      try {
        ws = new WebSocket(WS_URL);
      } catch (e) {
        console.error("[bridge] WebSocket constructor threw", e);
        registerDisconnectForUx(false);
        scheduleReconnect();
        return;
      }
      socket = ws;

      ws.onopen = () => {
        if (cancelled) {
          ws.close();
          return;
        }
        openedForCurrentSocket = true;
        backoffRef.current = INITIAL_BACKOFF_MS;
        setStatus("connected");
        hasEverOpenedSessionRef.current = true;
        bootFailureCountRef.current = 0;
        const st = useSessionStore.getState();
        st.setBootWebSocketFailed(false);
        st.resetBridgeReconnectUi();
        st.setBridgeHasEverConnected(true);
        st.addLiveLog({
          scope: "bridge",
          message: "Bridge connected",
        });
        console.info("[bridge] connected", WS_URL);
      };

      ws.onmessage = (ev) => handleIncoming(ev.data as string);

      ws.onerror = () => {
        setStatus("error");
        useSessionStore.getState().addLiveLog({
          scope: "bridge",
          message: "Bridge error",
        });
      };

      ws.onclose = () => {
        if (socket === ws) socket = null;
        setStatus("disconnected");
        registerDisconnectForUx(openedForCurrentSocket);
        useSessionStore.getState().addLiveLog({
          scope: "bridge",
          message: "Bridge disconnected; scheduling reconnect",
        });
        scheduleReconnect();
      };
    };

    connect();

    return () => {
      cancelled = true;
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current);
      if (socket) {
        socket.close();
        socket = null;
      }
    };
  }, [setStatus, handleIncoming, wsBootRetryToken]);
}
