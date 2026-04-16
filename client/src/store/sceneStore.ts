import { create } from "zustand";
import type * as THREE from "three";

export type HighlightSeverity = "info" | "warning" | "critical";

export const SEVERITY_COLORS: Record<HighlightSeverity, string> = {
  info: "#3b82f6",
  warning: "#f59e0b",
  critical: "#ef4444",
};

/** Default pulse speeds (Hz multipliers) when the backend doesn't specify one. */
export const SEVERITY_SPEED: Record<HighlightSeverity, number> = {
  info: 1.0,
  warning: 2.0,
  critical: 4.0,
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
  vehicleId: string | null;
  partRegistry: Map<string, PartEntry>;
  highlights: Map<string, HighlightEntry>;
  selectedPartUid: string | null;
  hoveredPartUid: string | null;
  xrayMode: boolean;
  focusTarget: FocusTarget | null;
  /** Bumped every time `resetCamera` is called — CameraController watches this. */
  cameraResetNonce: number;
  explodedStep: number | null;
  activeSequenceId: string | null;
  commandQueue: SceneCommand[];

  setVehicleId: (id: string | null) => void;
  setPartRegistry: (registry: Map<string, PartEntry>) => void;
  setXrayMode: (enabled: boolean) => void;
  toggleXrayMode: () => void;
  queueCommand: (cmd: SceneCommand) => void;
  consumeCommand: () => SceneCommand | undefined;
  applyHighlights: (
    partUids: string[],
    severity: HighlightSeverity,
    pulseSpeed: number,
  ) => void;
  /** Convenience: pick the default pulse speed from SEVERITY_SPEED. */
  highlightParts: (partUids: string[], severity: HighlightSeverity) => void;
  clearHighlights: () => void;
  selectPart: (uid: string | null) => void;
  setHoveredPart: (uid: string | null) => void;
  setFocus: (target: FocusTarget | null) => void;
  /** Convenience: produces a fresh FocusTarget so listeners always re-fire. */
  focusPart: (uid: string, zoomLevel?: number, animate?: boolean) => void;
  resetCamera: () => void;
  setActiveSequence: (sequenceId: string | null) => void;
  setExplodedStep: (step: number | null, sequenceId?: string) => void;
  nextExplodeStep: () => void;
  prevExplodeStep: () => void;
  resetExplode: () => void;
  reset: () => void;
}

export const useSceneStore = create<SceneState>((set, get) => ({
  vehicleId: "generic_dev_vehicle",
  partRegistry: new Map(),
  highlights: new Map(),
  selectedPartUid: null,
  hoveredPartUid: null,
  xrayMode: false,
  focusTarget: null,
  cameraResetNonce: 0,
  explodedStep: null,
  activeSequenceId: "spark_plug_cyl1",
  commandQueue: [],

  setVehicleId: (id) => set({ vehicleId: id }),

  setPartRegistry: (registry) => set({ partRegistry: registry }),

  setXrayMode: (enabled) => set({ xrayMode: enabled }),

  toggleXrayMode: () => set((s) => ({ xrayMode: !s.xrayMode })),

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

  highlightParts: (partUids, severity) =>
    get().applyHighlights(partUids, severity, SEVERITY_SPEED[severity]),

  clearHighlights: () => set({ highlights: new Map() }),

  selectPart: (uid) => set({ selectedPartUid: uid }),

  setHoveredPart: (uid) => set({ hoveredPartUid: uid }),

  setFocus: (target) => set({ focusTarget: target }),

  focusPart: (uid, zoomLevel = 1.0, animate = true) =>
    set({ focusTarget: { partUid: uid, zoomLevel, animate } }),

  resetCamera: () => set((s) => ({ cameraResetNonce: s.cameraResetNonce + 1 })),

  setActiveSequence: (sequenceId) => set({ activeSequenceId: sequenceId }),

  setExplodedStep: (step, sequenceId) =>
    set((s) => ({
      explodedStep: step,
      activeSequenceId: sequenceId ?? s.activeSequenceId,
    })),

  nextExplodeStep: () =>
    set((s) => ({ explodedStep: (s.explodedStep ?? 0) + 1 })),

  prevExplodeStep: () =>
    set((s) => {
      const cur = s.explodedStep ?? 0;
      const next = cur - 1;
      return { explodedStep: next < 1 ? null : next };
    }),

  resetExplode: () => set({ explodedStep: null }),

  reset: () =>
    set({
      vehicleId: null,
      partRegistry: new Map(),
      highlights: new Map(),
      selectedPartUid: null,
      hoveredPartUid: null,
      xrayMode: false,
      focusTarget: null,
      cameraResetNonce: 0,
      explodedStep: null,
      activeSequenceId: null,
      commandQueue: [],
    }),
}));
