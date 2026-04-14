import { create } from "zustand";
import type * as THREE from "three";

export type HighlightSeverity = "info" | "warning" | "critical";

export const SEVERITY_COLORS: Record<HighlightSeverity, string> = {
  info: "#3b82f6",
  warning: "#f59e0b",
  critical: "#ef4444",
};

export interface PartEntry {
  partUid: string;
  displayName: string;
  domain: string;
  system: string;
  subsystem: string;
  relatedDtcs: string[];
  partNumber?: string;
  relatedPids?: string[];
  connectedParts?: string[];
  disassemblyGroup?: string;
  torqueSpec?: number;
  materialZone?: string;
  meshRef: THREE.Object3D;
  originalPosition: [number, number, number];
}

export interface HighlightEntry {
  partUid: string;
  severity: HighlightSeverity;
  pulseSpeed: number;
  startedAt: number;
}

export interface FocusTarget {
  partUid: string;
  zoomLevel: number;
  animate: boolean;
}

export type SceneCommand =
  | {
      method: "highlight_parts";
      params: { part_uids: string[]; severity: HighlightSeverity; pulse_speed: number };
    }
  | {
      method: "focus_part";
      params: { part_uid: string; zoom_level: number; animate: boolean };
    }
  | {
      method: "explode_to_part";
      params: { target_part_uid: string; up_to_step: number };
    }
  | {
      method: "clear_highlights";
      params: Record<string, never>;
    };

interface SceneState {
  partRegistry: Map<string, PartEntry>;
  highlights: Map<string, HighlightEntry>;
  focusTarget: FocusTarget | null;
  explodeAmount: number;
  explodeStep: number;
  commandQueue: SceneCommand[];

  setPartRegistry: (registry: Map<string, PartEntry>) => void;
  queueCommand: (cmd: SceneCommand) => void;
  consumeCommand: () => SceneCommand | undefined;
  applyHighlights: (
    partUids: string[],
    severity: HighlightSeverity,
    pulseSpeed: number,
  ) => void;
  clearHighlights: () => void;
  setFocus: (target: FocusTarget | null) => void;
  setExplode: (amount: number, step?: number) => void;
  reset: () => void;
}

export const useSceneStore = create<SceneState>((set, get) => ({
  partRegistry: new Map(),
  highlights: new Map(),
  focusTarget: null,
  explodeAmount: 0,
  explodeStep: 0,
  commandQueue: [],

  setPartRegistry: (registry) => set({ partRegistry: registry }),

  queueCommand: (cmd) => set((s) => ({ commandQueue: [...s.commandQueue, cmd] })),

  consumeCommand: () => {
    const queue = get().commandQueue;
    if (queue.length === 0) return undefined;
    const [head, ...rest] = queue;
    set({ commandQueue: rest });
    return head;
  },

  applyHighlights: (partUids, severity, pulseSpeed) =>
    set((s) => {
      const next = new Map(s.highlights);
      const now = Date.now();
      for (const uid of partUids) {
        next.set(uid, { partUid: uid, severity, pulseSpeed, startedAt: now });
      }
      return { highlights: next };
    }),

  clearHighlights: () => set({ highlights: new Map() }),

  setFocus: (target) => set({ focusTarget: target }),

  setExplode: (amount, step) =>
    set((s) => ({
      explodeAmount: Math.max(0, Math.min(1, amount)),
      explodeStep: step ?? s.explodeStep,
    })),

  reset: () =>
    set({
      partRegistry: new Map(),
      highlights: new Map(),
      focusTarget: null,
      explodeAmount: 0,
      explodeStep: 0,
      commandQueue: [],
    }),
}));
