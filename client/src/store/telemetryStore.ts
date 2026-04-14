import { create } from "zustand";

export interface PidReading {
  pid: string;
  name: string;
  value: number;
  unit: string;
  timestamp: number;
}

export type AnomalyMethod = "threshold" | "zscore" | "isolation_forest";

export interface AnomalyFlag {
  sensor: string;
  method: AnomalyMethod;
  score: number;
  value: number;
  expectedRange: [number, number];
  timestamp: number;
}

interface TelemetryState {
  livePids: Map<string, PidReading>;
  history: PidReading[];
  anomalies: AnomalyFlag[];

  setPid: (reading: PidReading) => void;
  addAnomaly: (flag: AnomalyFlag) => void;
  clearAnomalies: () => void;
  reset: () => void;
}

const HISTORY_CAP = 1000;

export const useTelemetryStore = create<TelemetryState>((set) => ({
  livePids: new Map(),
  history: [],
  anomalies: [],

  setPid: (reading) =>
    set((s) => {
      const livePids = new Map(s.livePids);
      livePids.set(reading.pid, reading);
      const history = [...s.history, reading];
      if (history.length > HISTORY_CAP) {
        history.splice(0, history.length - HISTORY_CAP);
      }
      return { livePids, history };
    }),

  addAnomaly: (flag) => set((s) => ({ anomalies: [...s.anomalies, flag] })),

  clearAnomalies: () => set({ anomalies: [] }),

  reset: () => set({ livePids: new Map(), history: [], anomalies: [] }),
}));
