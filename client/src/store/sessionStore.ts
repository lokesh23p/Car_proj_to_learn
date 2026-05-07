import { create } from "zustand";

export type ConnectionStatus = "disconnected" | "connecting" | "connected" | "error";
export type DtcSeverity = "critical" | "high" | "medium" | "low";
export type DtcStatus = "stored" | "pending" | "permanent";
export type DiagnosisStatus = "active" | "in_repair" | "resolved" | "rejected";
export type UxPhase =
  | "boot"
  | "vehicle_connection"
  | "vehicle_ready"
  | "active_scan"
  | "scan_results"
  | "ai_analysis"
  | "confidence_gate"
  | "diagnosis_review"
  | "repair_workflow"
  | "step_failure_replan"
  | "session_completion";

export interface LiveLogEntry {
  id: string;
  ts: number;
  scope: "system" | "bridge" | "scan" | "ai" | "workflow" | "safety";
  message: string;
}

/** One step from the troubleshoot agent's repair plan. */
export interface RepairStep {
  index: number;
  instruction: string;
  tools: string[];
  torque_nm: number | null;
  warning: string | null;
  estimated_minutes: number;
  part_uids: string[];
  "3d_action": string;
  /** When true (or inferred from copy), UI requires an explicit CAN-write confirmation before Next. */
  requires_can_write?: boolean;
  outcome_details?: string | null;
  blocked?: boolean;
  replanned_from_step?: number;
  replan_reason?: string;
  motion?: Array<{
    part_uid: string;
    removal_axis: [number, number, number];
    explosion_distance: number;
  }>;
  outcome: string | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  text: string;
  timestamp: number;
  confidence?: number;
  citations?: string[];
  diagnosisId?: string;
}

export interface DetectedDTC {
  code: string;
  description: string;
  severity: DtcSeverity;
  status: DtcStatus;
  affectedPartUids: string[];
}

export interface Diagnosis {
  id: string;
  summary: string;
  rootCausePartUid: string | null;
  confidence: number;
  evidence: string[];
  alternatives: Array<Record<string, unknown>>;
  recommendedAction: string;
  safetyCritical?: boolean;
  affectedPartUids?: string[];
  severity?: DtcSeverity;
  status?: DiagnosisStatus;
}

export interface ConfirmationAlternative {
  label: string;
  partUid?: string;
  confidence?: number;
  description?: string;
}

export interface ConfirmationRequest {
  requestId: string;
  question: string;
  alternatives: ConfirmationAlternative[];
}

interface SessionState {
  sessionId: string;
  vin: string | null;
  vehicleProfileId: string | null;
  vehicleMake?: string;
  vehicleModel?: string;
  vehicleYear?: string;
  vehicleMileage?: string;
  messages: ChatMessage[];
  dtcs: DetectedDTC[];
  diagnoses: Diagnosis[];
  connectionStatus: ConnectionStatus;
  scanProgress: string | null;
  requestConfirmation: ConfirmationRequest | null;
  escalationStatus: string | null;
  hasScanRun: boolean;
  uxPhase: UxPhase;
  liveLog: LiveLogEntry[];

  /** Boot: WebSocket failed `BOOT_WS_FAILURE_THRESHOLD` times before first successful open. */
  bootWebSocketFailed: boolean;
  /** Optional degraded-capability warning after boot (e.g. vector DB unavailable). */
  bootDegradedWarning: string | null;
  /** True after the bridge socket has opened at least once this session. */
  bridgeHasEverConnected: boolean;
  /** Mid-session reconnect cycles since last successful open (UX: “attempt N of 5”). */
  bridgeReconnectAttempt: number;
  /** After `MID_SESSION_RECONNECT_MAX` failed reconnects, UI shows a blocking troubleshooting modal. */
  bridgeReconnectFatal: boolean;
  /** Incremented from the UI to reset boot-time WS failure counters and force a fresh socket. */
  wsBootRetryToken: number;
  /** Increment to request the Live Log drawer to open (impulse). */
  liveLogPeekNonce: number;
  /** Increment to scroll the bottom telemetry rail into view (live sensors). */
  sensorRailPeekNonce: number;

  /** True after technician taps “Run AI Diagnostic Analysis” until review or reset. */
  aiAnalysisSessionActive: boolean;
  /** True after “Review Diagnosis” — unlocks Phase 7 diagnosis_review UX. */
  diagnosisReviewEntered: boolean;

  // ── repair workflow ────────────────────────────────────────────
  repairSteps: RepairStep[];
  /** 1-based index of the currently active step. 0 = no active step. */
  activeRepairStep: number;
  isWorkflowActive: boolean;
  workflowSequenceId: string | null;
  /** Which diagnosis triggered the current workflow. */
  workflowDiagnosisId: string | null;
  /** Technician acknowledged Step 0 safety when anomalies/critical telemetry were present. */
  workflowSafetyAcknowledged: boolean;
  /** True from the moment a problem is reported until the backend's replanned steps arrive. */
  awaitingReplan: boolean;

  setSessionId: (id: string) => void;
  setVin: (vin: string) => void;
  setVehicleProfileId: (id: string) => void;
  setVehicleIdentity: (vehicle: {
    vin?: string | null;
    profileId?: string | null;
    make?: string;
    model?: string;
    year?: string | number;
    mileage?: string | number;
  }) => void;
  addMessage: (m: ChatMessage) => void;
  addDtc: (dtc: DetectedDTC) => void;
  setDtcs: (dtcs: DetectedDTC[]) => void;
  addDiagnosis: (d: Diagnosis) => void;
  setDiagnoses: (diagnoses: Diagnosis[]) => void;
  setConnectionStatus: (status: ConnectionStatus) => void;
  setScanProgress: (progress: string | null) => void;
  setRequestConfirmation: (req: ConfirmationRequest | null) => void;
  setEscalationStatus: (status: string | null) => void;
  setHasScanRun: (value: boolean) => void;
  setUxPhase: (phase: UxPhase) => void;
  addLiveLog: (entry: Omit<LiveLogEntry, "id" | "ts"> & { ts?: number }) => void;
  clearLiveLog: () => void;

  setBootWebSocketFailed: (value: boolean) => void;
  setBootDegradedWarning: (message: string | null) => void;
  setBridgeHasEverConnected: (value: boolean) => void;
  setBridgeReconnectAttempt: (n: number) => void;
  setBridgeReconnectFatal: (value: boolean) => void;
  bumpWsBootRetry: () => void;
  resetBridgeReconnectUi: () => void;
  peekLiveLog: () => void;
  peekSensorRail: () => void;
  /** Starts Phase 5 AI analysis session (bottom sheet + reasoning rail). */
  startAiAnalysisSession: () => void;
  /** Technician acknowledges hypotheses → Phase 7 (closes AI bottom sheet). */
  enterDiagnosisReview: () => void;
  /** Clears AI session flags (e.g. Clear diagnoses). */
  resetAnalysisUx: () => void;
  /** Begin a fresh scan while preserving long-lived session context. */
  beginScan: () => void;
  /** Start the workflow with the given steps and sequence ID. */
  setWorkflow: (steps: RepairStep[], sequenceId: string | null, activeStep?: number) => void;
  /** Advance to the next step. If already on the last step, marks complete. */
  advanceStep: () => void;
  /** Retreat to the previous step. No-op at step 1. */
  retreatStep: () => void;
  /** Record a technician outcome on a specific step. */
  updateStepOutcome: (index: number, outcome: string) => void;
  /** Clear the workflow panel (after completion or dismiss). */
  clearWorkflow: () => void;
  /** Acknowledge Step 0 safety gate (required before advancing when anomalies are present). */
  acknowledgeWorkflowSafety: () => void;
  /** Update the lifecycle status of a specific diagnosis. */
  updateDiagnosisStatus: (id: string, status: DiagnosisStatus) => void;
  /** Pin which diagnosis triggered the active workflow. */
  setWorkflowDiagnosisId: (id: string | null) => void;
  setAwaitingReplan: (value: boolean) => void;
  reset: () => void;
}

const newSessionId = () =>
  `sess-${Math.random().toString(36).slice(2, 10)}-${Date.now().toString(36)}`;

export const useSessionStore = create<SessionState>((set) => ({
  sessionId: newSessionId(),
  vin: null,
  vehicleProfileId: null,
  vehicleMake: "",
  vehicleModel: "",
  vehicleYear: "",
  vehicleMileage: "",
  messages: [],
  dtcs: [],
  diagnoses: [],
  connectionStatus: "disconnected",
  scanProgress: null,
  requestConfirmation: null,
  escalationStatus: null,
  hasScanRun: false,
  uxPhase: "vehicle_connection",
  liveLog: [],

  bootWebSocketFailed: false,
  bootDegradedWarning: null,
  bridgeHasEverConnected: false,
  bridgeReconnectAttempt: 0,
  bridgeReconnectFatal: false,
  wsBootRetryToken: 0,
  liveLogPeekNonce: 0,
  sensorRailPeekNonce: 0,

  aiAnalysisSessionActive: false,
  diagnosisReviewEntered: false,

  repairSteps: [],
  activeRepairStep: 0,
  isWorkflowActive: false,
  workflowSequenceId: null,
  workflowDiagnosisId: null,
  workflowSafetyAcknowledged: false,
  awaitingReplan: false,

  setSessionId: (id) => set({ sessionId: id }),
  setVin: (vin) => set({ vin }),
  setVehicleProfileId: (id) => set({ vehicleProfileId: id }),
  setVehicleIdentity: (vehicle) =>
    set((s) => ({
      vin: vehicle.vin ?? s.vin,
      vehicleProfileId: vehicle.profileId ?? s.vehicleProfileId,
      vehicleMake: vehicle.make ?? s.vehicleMake,
      vehicleModel: vehicle.model ?? s.vehicleModel,
      vehicleYear:
        vehicle.year === undefined ? s.vehicleYear : String(vehicle.year),
      vehicleMileage:
        vehicle.mileage === undefined ? s.vehicleMileage : String(vehicle.mileage),
    })),
  addMessage: (m) => set((s) => ({ messages: [...s.messages, m] })),
  addDtc: (dtc) => set((s) => ({ dtcs: [...s.dtcs, dtc] })),
  setDtcs: (dtcs) => set({ dtcs }),
  addDiagnosis: (d) => set((s) => ({ diagnoses: [...s.diagnoses, d] })),
  setDiagnoses: (diagnoses) => set({ diagnoses }),
  setConnectionStatus: (status) => set({ connectionStatus: status }),
  setScanProgress: (progress) => set({ scanProgress: progress }),
  setRequestConfirmation: (req) => set({ requestConfirmation: req }),
  setEscalationStatus: (status) => set({ escalationStatus: status }),
  setHasScanRun: (value) => set({ hasScanRun: value }),
  setUxPhase: (phase) => set({ uxPhase: phase }),
  addLiveLog: (entry) =>
    set((s) => ({
      liveLog: [
        ...s.liveLog.slice(-299),
        {
          id: `log-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          ts: entry.ts ?? Date.now(),
          scope: entry.scope,
          message: entry.message,
        },
      ],
    })),
  clearLiveLog: () => set({ liveLog: [] }),

  setBootWebSocketFailed: (value) => set({ bootWebSocketFailed: value }),
  setBootDegradedWarning: (message) => set({ bootDegradedWarning: message }),
  setBridgeHasEverConnected: (value) => set({ bridgeHasEverConnected: value }),
  setBridgeReconnectAttempt: (n) => set({ bridgeReconnectAttempt: n }),
  setBridgeReconnectFatal: (value) => set({ bridgeReconnectFatal: value }),
  bumpWsBootRetry: () =>
    set((s) => ({
      wsBootRetryToken: s.wsBootRetryToken + 1,
      bootWebSocketFailed: false,
      bridgeReconnectFatal: false,
      bridgeReconnectAttempt: 0,
    })),
  resetBridgeReconnectUi: () =>
    set({ bridgeReconnectAttempt: 0, bridgeReconnectFatal: false }),

  peekLiveLog: () => set((s) => ({ liveLogPeekNonce: s.liveLogPeekNonce + 1 })),
  peekSensorRail: () => set((s) => ({ sensorRailPeekNonce: s.sensorRailPeekNonce + 1 })),

  startAiAnalysisSession: () =>
    set({
      aiAnalysisSessionActive: true,
      diagnosisReviewEntered: false,
    }),

  enterDiagnosisReview: () =>
    set({
      diagnosisReviewEntered: true,
      aiAnalysisSessionActive: false,
    }),

  resetAnalysisUx: () =>
    set({
      aiAnalysisSessionActive: false,
      diagnosisReviewEntered: false,
    }),

  beginScan: () =>
    set({
      dtcs: [],
      diagnoses: [],
      requestConfirmation: null,
      escalationStatus: null,
      hasScanRun: false,
      uxPhase: "active_scan",
      repairSteps: [],
      activeRepairStep: 0,
      isWorkflowActive: false,
      workflowSequenceId: null,
      workflowDiagnosisId: null,
      workflowSafetyAcknowledged: false,
      aiAnalysisSessionActive: false,
      diagnosisReviewEntered: false,
    }),

  setWorkflow: (steps, sequenceId, activeStep) =>
    set({
      repairSteps: steps,
      activeRepairStep: steps.length > 0 ? activeStep ?? 1 : 0,
      isWorkflowActive: steps.length > 0,
      workflowSequenceId: sequenceId,
      workflowSafetyAcknowledged: false,
      awaitingReplan: false,
    }),

  advanceStep: () =>
    set((s) => {
      const next = s.activeRepairStep + 1;
      if (next > s.repairSteps.length) return {};
      return { activeRepairStep: next };
    }),

  retreatStep: () =>
    set((s) => {
      const prev = s.activeRepairStep - 1;
      return { activeRepairStep: prev < 1 ? 1 : prev };
    }),

  updateStepOutcome: (index, outcome) =>
    set((s) => ({
      repairSteps: s.repairSteps.map((step) =>
        step.index === index ? { ...step, outcome } : step,
      ),
    })),

  clearWorkflow: () =>
    set({
      repairSteps: [],
      activeRepairStep: 0,
      isWorkflowActive: false,
      workflowSequenceId: null,
      workflowDiagnosisId: null,
      workflowSafetyAcknowledged: false,
      awaitingReplan: false,
    }),

  acknowledgeWorkflowSafety: () => set({ workflowSafetyAcknowledged: true }),

  updateDiagnosisStatus: (id, status) =>
    set((s) => ({
      diagnoses: s.diagnoses.map((d) =>
        d.id === id ? { ...d, status } : d,
      ),
    })),

  setWorkflowDiagnosisId: (id) => set({ workflowDiagnosisId: id }),
  setAwaitingReplan: (value) => set({ awaitingReplan: value }),

  reset: () =>
    set({
      sessionId: newSessionId(),
      vin: null,
      vehicleProfileId: null,
      vehicleMake: "",
      vehicleModel: "",
      vehicleYear: "",
      vehicleMileage: "",
      messages: [],
      dtcs: [],
      diagnoses: [],
      scanProgress: null,
      requestConfirmation: null,
      escalationStatus: null,
      hasScanRun: false,
      uxPhase: "vehicle_connection",
      liveLog: [],
      repairSteps: [],
      activeRepairStep: 0,
      isWorkflowActive: false,
      workflowSequenceId: null,
      workflowDiagnosisId: null,
      workflowSafetyAcknowledged: false,
      awaitingReplan: false,
      bootWebSocketFailed: false,
      bootDegradedWarning: null,
      bridgeHasEverConnected: false,
      bridgeReconnectAttempt: 0,
      bridgeReconnectFatal: false,
      wsBootRetryToken: 0,
      liveLogPeekNonce: 0,
      sensorRailPeekNonce: 0,
      aiAnalysisSessionActive: false,
      diagnosisReviewEntered: false,
    }),
}));
