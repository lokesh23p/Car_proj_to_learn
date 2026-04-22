import { create } from "zustand";

export type ConnectionStatus = "disconnected" | "connecting" | "connected" | "error";
export type DtcSeverity = "critical" | "high" | "medium" | "low";
export type DtcStatus = "stored" | "pending" | "permanent";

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
  messages: ChatMessage[];
  dtcs: DetectedDTC[];
  diagnoses: Diagnosis[];
  connectionStatus: ConnectionStatus;
  scanProgress: string | null;
  requestConfirmation: ConfirmationRequest | null;
  escalationStatus: string | null;

  // ── repair workflow ────────────────────────────────────────────
  repairSteps: RepairStep[];
  /** 1-based index of the currently active step. 0 = no active step. */
  activeRepairStep: number;
  isWorkflowActive: boolean;
  workflowSequenceId: string | null;

  setSessionId: (id: string) => void;
  setVin: (vin: string) => void;
  setVehicleProfileId: (id: string) => void;
  addMessage: (m: ChatMessage) => void;
  addDtc: (dtc: DetectedDTC) => void;
  setDtcs: (dtcs: DetectedDTC[]) => void;
  addDiagnosis: (d: Diagnosis) => void;
  setDiagnoses: (diagnoses: Diagnosis[]) => void;
  setConnectionStatus: (status: ConnectionStatus) => void;
  setScanProgress: (progress: string | null) => void;
  setRequestConfirmation: (req: ConfirmationRequest | null) => void;
  setEscalationStatus: (status: string | null) => void;
  /** Start the workflow with the given steps and sequence ID. */
  setWorkflow: (steps: RepairStep[], sequenceId: string | null) => void;
  /** Advance to the next step. If already on the last step, marks complete. */
  advanceStep: () => void;
  /** Retreat to the previous step. No-op at step 1. */
  retreatStep: () => void;
  /** Record a technician outcome on a specific step. */
  updateStepOutcome: (index: number, outcome: string) => void;
  /** Clear the workflow panel (after completion or dismiss). */
  clearWorkflow: () => void;
  reset: () => void;
}

const newSessionId = () =>
  `sess-${Math.random().toString(36).slice(2, 10)}-${Date.now().toString(36)}`;

export const useSessionStore = create<SessionState>((set) => ({
  sessionId: newSessionId(),
  vin: null,
  vehicleProfileId: null,
  messages: [],
  dtcs: [],
  diagnoses: [],
  connectionStatus: "disconnected",
  scanProgress: null,
  requestConfirmation: null,
  escalationStatus: null,

  repairSteps: [],
  activeRepairStep: 0,
  isWorkflowActive: false,
  workflowSequenceId: null,

  setSessionId: (id) => set({ sessionId: id }),
  setVin: (vin) => set({ vin }),
  setVehicleProfileId: (id) => set({ vehicleProfileId: id }),
  addMessage: (m) => set((s) => ({ messages: [...s.messages, m] })),
  addDtc: (dtc) => set((s) => ({ dtcs: [...s.dtcs, dtc] })),
  setDtcs: (dtcs) => set({ dtcs }),
  addDiagnosis: (d) => set((s) => ({ diagnoses: [...s.diagnoses, d] })),
  setDiagnoses: (diagnoses) => set({ diagnoses }),
  setConnectionStatus: (status) => set({ connectionStatus: status }),
  setScanProgress: (progress) => set({ scanProgress: progress }),
  setRequestConfirmation: (req) => set({ requestConfirmation: req }),
  setEscalationStatus: (status) => set({ escalationStatus: status }),

  setWorkflow: (steps, sequenceId) =>
    set({
      repairSteps: steps,
      activeRepairStep: steps.length > 0 ? 1 : 0,
      isWorkflowActive: steps.length > 0,
      workflowSequenceId: sequenceId,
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
    }),

  reset: () =>
    set({
      sessionId: newSessionId(),
      vin: null,
      vehicleProfileId: null,
      messages: [],
      dtcs: [],
      diagnoses: [],
      scanProgress: null,
      requestConfirmation: null,
      escalationStatus: null,
      repairSteps: [],
      activeRepairStep: 0,
      isWorkflowActive: false,
      workflowSequenceId: null,
    }),
}));

