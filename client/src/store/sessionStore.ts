import { create } from "zustand";

export type ConnectionStatus = "disconnected" | "connecting" | "connected" | "error";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  text: string;
  timestamp: number;
  confidence?: number;
  citations?: string[];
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
}

interface SessionState {
  sessionId: string;
  vin: string | null;
  vehicleProfileId: string | null;
  messages: ChatMessage[];
  diagnoses: Diagnosis[];
  connectionStatus: ConnectionStatus;

  setSessionId: (id: string) => void;
  setVin: (vin: string) => void;
  setVehicleProfileId: (id: string) => void;
  addMessage: (m: ChatMessage) => void;
  addDiagnosis: (d: Diagnosis) => void;
  setConnectionStatus: (status: ConnectionStatus) => void;
  reset: () => void;
}

const newSessionId = () =>
  `sess-${Math.random().toString(36).slice(2, 10)}-${Date.now().toString(36)}`;

export const useSessionStore = create<SessionState>((set) => ({
  sessionId: newSessionId(),
  vin: null,
  vehicleProfileId: null,
  messages: [],
  diagnoses: [],
  connectionStatus: "disconnected",

  setSessionId: (id) => set({ sessionId: id }),
  setVin: (vin) => set({ vin }),
  setVehicleProfileId: (id) => set({ vehicleProfileId: id }),
  addMessage: (m) => set((s) => ({ messages: [...s.messages, m] })),
  addDiagnosis: (d) => set((s) => ({ diagnoses: [...s.diagnoses, d] })),
  setConnectionStatus: (status) => set({ connectionStatus: status }),
  reset: () =>
    set({
      sessionId: newSessionId(),
      vin: null,
      vehicleProfileId: null,
      messages: [],
      diagnoses: [],
    }),
}));
