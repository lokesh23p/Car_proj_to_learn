"use client";

import { useEffect, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";

import {
  SEVERITY_COLORS,
  useSceneStore,
  type HighlightEntry,
  type HighlightSeverity,
} from "@/store/sceneStore";

/** Subtle constant glow for the click-selected part (no pulse). */
const SELECT_EMISSIVE_HEX = "#ffffff";
const SELECT_EMISSIVE_INTENSITY = 0.35;

interface SwapState {
  /** Material we cloned + assigned for the highlight effect. */
  highlightMaterial: THREE.MeshStandardMaterial;
  /** The original mesh material we replaced (single, not array). */
  savedOriginal: THREE.Material | THREE.Material[];
  severity: HighlightSeverity;
}

interface SelectionState {
  uid: string;
  selectionMaterial: THREE.MeshStandardMaterial;
  savedOriginal: THREE.Material | THREE.Material[];
}

function makeSelectionMaterial(base?: THREE.Material): THREE.MeshStandardMaterial {
  // Clone the base when it's a MeshStandardMaterial so we keep the part's
  // original color, then layer the selection glow on top.
  if (base instanceof THREE.MeshStandardMaterial) {
    const cloned = base.clone();
    cloned.emissive = new THREE.Color(SELECT_EMISSIVE_HEX);
    cloned.emissiveIntensity = SELECT_EMISSIVE_INTENSITY;
    cloned.needsUpdate = true;
    return cloned;
  }
  return new THREE.MeshStandardMaterial({
    color: new THREE.Color("#cccccc"),
    emissive: new THREE.Color(SELECT_EMISSIVE_HEX),
    emissiveIntensity: SELECT_EMISSIVE_INTENSITY,
  });
}

function makeHighlightMaterial(severity: HighlightSeverity): THREE.MeshStandardMaterial {
  const colorHex = SEVERITY_COLORS[severity];
  const mat = new THREE.MeshStandardMaterial({
    color: new THREE.Color(colorHex),
    emissive: new THREE.Color(colorHex),
    emissiveIntensity: 0.3,
    metalness: 0.2,
    roughness: 0.4,
  });
  return mat;
}

/**
 * PartHighlighter — drives material swaps and pulse animation for highlighted
 * parts. Mount inside <Canvas>; renders nothing.
 *
 * Why this lives outside PartMesh: our scene is a single <primitive object={scene} />
 * loaded from GLB, so we don't get one React component per part. Instead we
 * traverse the registry each frame and mutate materials in place. That keeps
 * the GLB loader pattern intact and avoids re-mounting hundreds of meshes.
 */
export function PartHighlighter() {
  const swappedRef = useRef<Map<string, SwapState>>(new Map());
  const selectionRef = useRef<SelectionState | null>(null);

  useFrame(({ clock }) => {
    const { partRegistry, highlights, selectedPartUid } = useSceneStore.getState();
    const swapped = swappedRef.current;

    // ── 1. Apply / refresh swaps for active highlights ────────────
    for (const [uid, hl] of highlights) {
      const part = partRegistry.get(uid);
      if (!part) continue;
      const mesh = part.meshRef as THREE.Mesh;

      let state = swapped.get(uid);
      if (!state || state.severity !== hl.severity) {
        // First time, or severity changed → rebuild highlight material.
        if (state) {
          // restore previous before rebuilding so savedOriginal stays correct
          mesh.material = state.savedOriginal;
        }
        const highlightMaterial = makeHighlightMaterial(hl.severity);
        const savedOriginal = mesh.material;
        mesh.material = highlightMaterial;
        state = { highlightMaterial, savedOriginal, severity: hl.severity };
        swapped.set(uid, state);
      }

      const speed = hl.pulseSpeed || 1.0;
      const t = clock.getElapsedTime();
      const pulse = 0.3 + 0.7 * (Math.sin(t * speed * Math.PI) * 0.5 + 0.5);
      state.highlightMaterial.emissiveIntensity = pulse;
    }

    // ── 2. Restore meshes whose highlight was removed ─────────────
    for (const [uid, state] of Array.from(swapped.entries())) {
      if (highlights.has(uid)) continue;
      const part = partRegistry.get(uid);
      if (part) {
        const mesh = part.meshRef as THREE.Mesh;
        mesh.material = state.savedOriginal;
      }
      state.highlightMaterial.dispose();
      swapped.delete(uid);
    }

    // ── 3. Selection glow (constant, no pulse) ────────────────────
    // Highlight always wins — clear any selection swap if the selected
    // part is also highlighted, or if the selection target moved.
    const sel = selectionRef.current;
    const wantSelection =
      selectedPartUid && !highlights.has(selectedPartUid)
        ? selectedPartUid
        : null;

    if (sel && sel.uid !== wantSelection) {
      const part = partRegistry.get(sel.uid);
      if (part) {
        (part.meshRef as THREE.Mesh).material = sel.savedOriginal;
      }
      sel.selectionMaterial.dispose();
      selectionRef.current = null;
    }

    if (wantSelection && selectionRef.current === null) {
      const part = partRegistry.get(wantSelection);
      if (part) {
        const mesh = part.meshRef as THREE.Mesh;
        const baseMat = Array.isArray(mesh.material) ? mesh.material[0] : mesh.material;
        const selectionMaterial = makeSelectionMaterial(baseMat);
        const savedOriginal = mesh.material;
        mesh.material = selectionMaterial;
        selectionRef.current = { uid: wantSelection, selectionMaterial, savedOriginal };
      }
    }
  });

  // On unmount, restore every swapped material so dev hot-reload doesn't
  // leave the scene stuck in a highlighted state.
  useEffect(() => {
    const swapped = swappedRef.current;
    return () => {
      const { partRegistry } = useSceneStore.getState();
      for (const [uid, state] of swapped) {
        const part = partRegistry.get(uid);
        if (part) {
          (part.meshRef as THREE.Mesh).material = state.savedOriginal;
        }
        state.highlightMaterial.dispose();
      }
      swapped.clear();
      const sel = selectionRef.current;
      if (sel) {
        const part = partRegistry.get(sel.uid);
        if (part) {
          (part.meshRef as THREE.Mesh).material = sel.savedOriginal;
        }
        sel.selectionMaterial.dispose();
        selectionRef.current = null;
      }
    };
  }, []);

  return null;
}

/** Exposed so the dev console (or tests) can dispose stale highlight materials. */
export function describeHighlights(): HighlightEntry[] {
  return Array.from(useSceneStore.getState().highlights.values());
}
