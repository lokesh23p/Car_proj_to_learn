import { create } from "zustand";

export interface PidReading {
  pid: string;
  name: string;
  value: number;
  unit: string;
  timestamp: number;
}

/** A single point in a PID's time-series history. */
export interface PidHistoryPoint {
  t: number; // Unix ms
  v: number;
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

export interface CriticalSensorAlert {
  id: string;
  pid: string;
  sensorName: string;
  value: number;
  unit: string;
  limit: number;
  band?: string;
  timestamp: number;
}

export type RulTrend = "stable" | "degrading" | "critical" | "insufficient_data";

export interface RulEstimate {
  partUid: string;
  component: string;
  subsystem: string;
  healthScore: number;
  rulHours: number;
  confidence: number;
  degradationTrend: RulTrend;
  nextServiceRecommendation: string;
  model: string;
}

interface TelemetryState {
  /** Latest reading per PID key. */
  livePids: Map<string, PidReading>;
  /** Per-PID history, bounded to PID_HISTORY_CAP samples each. */
  pidHistory: Record<string, PidHistoryPoint[]>;
  /** Flat global history (for compatibility). Bounded to HISTORY_CAP. */
  history: PidReading[];
  /** PIDs currently above warning or critical threshold. */
  anomalyFlags: string[];
  /** Structured anomaly flags from the sensor agent. */
  anomalies: AnomalyFlag[];
  /** Current critical threshold alerts from the live stream. */
  criticalAlerts: CriticalSensorAlert[];
  /** Backend-owned Remaining Useful Life estimates. */
  rulEstimates: RulEstimate[];

  setPid: (reading: PidReading) => void;
  /** Bulk-update from a streaming update_sensors event. */
  setPidValues: (pids: PidReading[]) => void;
  setAnomalyFlags: (flags: string[]) => void;
  setCriticalAlerts: (alerts: CriticalSensorAlert[]) => void;
  setRulEstimates: (estimates: RulEstimate[]) => void;
  addAnomaly: (flag: AnomalyFlag) => void;
  clearAnomalies: () => void;
  reset: () => void;
}

const HISTORY_CAP = 1000;
const PID_HISTORY_CAP = 120; // 60 s at 0.5 s / sample

function appendCapped<T>(arr: T[], item: T, cap: number): T[] {
  const next = [...arr, item];
  if (next.length > cap) next.splice(0, next.length - cap);
  return next;
}

export const useTelemetryStore = create<TelemetryState>((set) => ({
  livePids: new Map(),
  pidHistory: {},
  history: [],
  anomalyFlags: [],
  anomalies: [],
  criticalAlerts: [],
  rulEstimates: [],

  setPid: (reading) =>
    set((s) => {
      const livePids = new Map(s.livePids);
      livePids.set(reading.pid, reading);

      const prev = s.pidHistory[reading.pid] ?? [];
      const pidHistory = {
        ...s.pidHistory,
        [reading.pid]: appendCapped(prev, { t: reading.timestamp, v: reading.value }, PID_HISTORY_CAP),
      };

      return {
        livePids,
        pidHistory,
        history: appendCapped(s.history, reading, HISTORY_CAP),
      };
    }),

  setPidValues: (pids) =>
    set((s) => {
      const livePids = new Map(s.livePids);
      const pidHistory = { ...s.pidHistory };
      let history = [...s.history];

      for (const reading of pids) {
        livePids.set(reading.pid, reading);

        const prev = pidHistory[reading.pid] ?? [];
        pidHistory[reading.pid] = appendCapped(
          prev,
          { t: reading.timestamp * 1000, v: reading.value },
          PID_HISTORY_CAP,
        );
        history = appendCapped(history, reading, HISTORY_CAP);
      }

      return { livePids, pidHistory, history };
    }),

  setAnomalyFlags: (flags) => set({ anomalyFlags: flags }),

  setCriticalAlerts: (alerts) => set({ criticalAlerts: alerts }),

  setRulEstimates: (estimates) => set({ rulEstimates: estimates }),

  addAnomaly: (flag) => set((s) => ({ anomalies: [...s.anomalies, flag] })),

  clearAnomalies: () => set({ anomalies: [], anomalyFlags: [], criticalAlerts: [] }),

  reset: () =>
    set({
      livePids: new Map(),
      pidHistory: {},
      history: [],
      anomalyFlags: [],
      anomalies: [],
      criticalAlerts: [],
      rulEstimates: [],
    }),
}));
