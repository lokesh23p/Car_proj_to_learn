import { create } from "zustand";
import type * as THREE from "three";

export type HighlightSeverity = "info" | "high" | "warning" | "critical";

export const SEVERITY_COLORS: Record<HighlightSeverity, string> = {
  info: "#3b82f6",
  high: "#f59e0b",
  warning: "#f59e0b",
  critical: "#ef4444",
};

/** Default pulse speeds (Hz multipliers) when the backend doesn't specify one. */
export const SEVERITY_SPEED: Record<HighlightSeverity, number> = {
  info: 1.0,
  high: 2.5,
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
  childMeshRefs?: THREE.Mesh[];
}

export interface HighlightEntry {
  partUid: string;
  severity: HighlightSeverity;
  pulseSpeed: number;
  startedAt: number;
}

export interface RulOverlayEntry {
  partUid: string;
  healthScore: number;
  confidence: number;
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
    }
  | {
      method: "show_rul_overlay";
      params: { estimates: RulOverlayEntry[] };
    };

interface SceneState {
  vehicleId: string | null;
  partRegistry: Map<string, PartEntry>;
  highlights: Map<string, HighlightEntry>;
  rulOverlays: Map<string, RulOverlayEntry>;
  selectedPartUid: string | null;
  hoveredPartUid: string | null;
  xrayMode: boolean;
  focusTarget: FocusTarget | null;
  /** Bumped every time `resetCamera` is called — CameraController watches this. */
  cameraResetNonce: number;
  /** Bumped when HUD (or other UI) requests dolly zoom; `lastCameraDollyDistance` is the delta for that step. */
  cameraDollyNonce: number;
  lastCameraDollyDistance: number;
  /** Horizontal orbit nudge (radians); `CameraController` applies `rotate(delta, 0, true)`. */
  cameraRotateNonce: number;
  lastCameraRotateAzimuth: number;
  explodedStep: number | null;
  activeSequenceId: string | null;
  commandQueue: SceneCommand[];
  /**
   * True once all parts have finished lerping to their targets after the last
   * explode step change. ExplodedView sets this false when a new step begins
   * and true when the animation frame reports all parts settled.
   * WorkflowPanel reads this to gate the "Next Step" button.
   */
  animationSettled: boolean;

  setVehicleId: (id: string | null) => void;
  setPartRegistry: (registry: Map<string, PartEntry>) => void;
  setXrayMode: (enabled: boolean) => void;
  toggleXrayMode: () => void;
  queueCommand: (cmd: SceneCommand) => void;
  consumeCommand: () => SceneCommand | undefined;
  setAnimationSettled: (settled: boolean) => void;
  applyHighlights: (
    partUids: string[],
    severity: HighlightSeverity,
    pulseSpeed: number,
  ) => void;
  /** Convenience: pick default pulse speed unless explicitly provided. */
  highlightParts: (
    partUids: string[],
    severity: HighlightSeverity,
    pulseSpeed?: number,
  ) => void;
  clearHighlights: () => void;
  applyRulOverlay: (estimates: RulOverlayEntry[]) => void;
  clearRulOverlay: () => void;
  selectPart: (uid: string | null) => void;
  setHoveredPart: (uid: string | null) => void;
  setFocus: (target: FocusTarget | null) => void;
  /** Convenience: produces a fresh FocusTarget so listeners always re-fire. */
  focusPart: (uid: string, zoomLevel?: number, animate?: boolean) => void;
  resetCamera: () => void;
  /** Positive = zoom in (dolly toward target), negative = zoom out. Uses camera-controls `dolly` distance. */
  requestCameraDolly: (distance: number) => void;
  /** Positive = orbit right; negative = orbit left. Applied as `rotate(delta, 0, true)` on `CameraControls`. */
  requestCameraRotateAzimuth: (deltaRadians: number) => void;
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
  rulOverlays: new Map(),
  selectedPartUid: null,
  hoveredPartUid: null,
  xrayMode: true,
  focusTarget: null,
  cameraResetNonce: 0,
  cameraDollyNonce: 0,
  lastCameraDollyDistance: 0,
  cameraRotateNonce: 0,
  lastCameraRotateAzimuth: 0,
  explodedStep: null,
  activeSequenceId: null,
  commandQueue: [],
  animationSettled: true,

  setVehicleId: (id) => set({ vehicleId: id }),

  setPartRegistry: (registry) => set({ partRegistry: registry }),

  setXrayMode: (enabled) => set({ xrayMode: enabled }),

  toggleXrayMode: () => set({ xrayMode: true }),

  queueCommand: (cmd) => set((s) => ({ commandQueue: [...s.commandQueue, cmd] })),

  setAnimationSettled: (settled) => set({ animationSettled: settled }),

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
        if (!s.partRegistry.has(uid)) {
          console.warn(`[applyHighlights] unknown part UID skipped: "${uid}"`);
          continue;
        }
        next.set(uid, { partUid: uid, severity, pulseSpeed, startedAt: now });
      }
      return { highlights: next };
    }),

  highlightParts: (partUids, severity, pulseSpeed) =>
    get().applyHighlights(
      partUids,
      severity,
      pulseSpeed ?? SEVERITY_SPEED[severity],
    ),

  clearHighlights: () => set({ highlights: new Map() }),

  applyRulOverlay: (estimates) =>
    set({
      rulOverlays: new Map(estimates.map((estimate) => [estimate.partUid, estimate])),
    }),

  clearRulOverlay: () => set({ rulOverlays: new Map() }),

  selectPart: (uid) => set({ selectedPartUid: uid }),

  setHoveredPart: (uid) => set({ hoveredPartUid: uid }),

  setFocus: (target) => set({ focusTarget: target }),

  focusPart: (uid, zoomLevel = 1.0, animate = true) =>
    set({ focusTarget: { partUid: uid, zoomLevel, animate } }),

  resetCamera: () => set((s) => ({ cameraResetNonce: s.cameraResetNonce + 1, focusTarget: null })),

  requestCameraDolly: (distance) =>
    set((s) => ({
      cameraDollyNonce: s.cameraDollyNonce + 1,
      lastCameraDollyDistance: distance,
    })),

  requestCameraRotateAzimuth: (deltaRadians) =>
    set((s) => ({
      cameraRotateNonce: s.cameraRotateNonce + 1,
      lastCameraRotateAzimuth: deltaRadians,
    })),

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

  resetExplode: () => set({ explodedStep: null, activeSequenceId: null, animationSettled: true }),

  reset: () =>
    set({
      vehicleId: null,
      partRegistry: new Map(),
      highlights: new Map(),
      rulOverlays: new Map(),
      selectedPartUid: null,
      hoveredPartUid: null,
      xrayMode: true,
      focusTarget: null,
      cameraResetNonce: 0,
      cameraDollyNonce: 0,
      lastCameraDollyDistance: 0,
      cameraRotateNonce: 0,
      lastCameraRotateAzimuth: 0,
      explodedStep: null,
      activeSequenceId: null,
      commandQueue: [],
      animationSettled: true,
    }),
}));
