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
import { healthColorForScore } from "./rulOverlay";
import { XRAY_BODY_ZONE } from "./partMeshes";

/** Subtle constant glow for the click-selected part (no pulse). */
const SELECT_EMISSIVE_HEX = "#ffffff";
const SELECT_EMISSIVE_INTENSITY = 0.90;

interface SwapState {
  highlightMaterial: THREE.MeshStandardMaterial;
  savedOriginal: THREE.Material | THREE.Material[];
  severity: HighlightSeverity;
  pulseSpeed: number;
  childSwaps: Array<{
    mesh: THREE.Mesh;
    highlightMaterial: THREE.MeshStandardMaterial;
    savedOriginal: THREE.Material | THREE.Material[];
  }>;
}

interface SelectionState {
  uid: string;
  selectionMaterial: THREE.MeshStandardMaterial;
  savedOriginal: THREE.Material | THREE.Material[];
}

interface RulSwapState {
  overlayMaterial: THREE.MeshStandardMaterial;
  savedOriginal: THREE.Material | THREE.Material[];
  healthScore: number;
  childSwaps: Array<{
    mesh: THREE.Mesh;
    overlayMaterial: THREE.MeshStandardMaterial;
    savedOriginal: THREE.Material | THREE.Material[];
  }>;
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

function makeRulMaterial(healthScore: number): THREE.MeshStandardMaterial {
  const colorHex = healthColorForScore(healthScore);
  return new THREE.MeshStandardMaterial({
    color: new THREE.Color(colorHex),
    emissive: new THREE.Color(colorHex),
    emissiveIntensity: 0.22,
    metalness: 0.15,
    roughness: 0.48,
    transparent: true,
    opacity: 0.82,
  });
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
  const rulSwappedRef = useRef<Map<string, RulSwapState>>(new Map());
  const selectionRef = useRef<SelectionState | null>(null);

  useFrame(({ clock }) => {
    const { partRegistry, highlights, selectedPartUid, rulOverlays } = useSceneStore.getState();
    const swapped = swappedRef.current;
    const rulSwapped = rulSwappedRef.current;
    const t = clock.getElapsedTime();

    // ── 1. Apply / refresh RUL health overlays ────────────────────
    for (const [uid, overlay] of rulOverlays) {
      const part = partRegistry.get(uid);
      if (!part) continue;
      if (part.materialZone === XRAY_BODY_ZONE) continue;
      const mesh = part.meshRef as THREE.Mesh;
      const meshIsMesh = mesh instanceof THREE.Mesh;

      let state = rulSwapped.get(uid);
      if (!state || state.healthScore !== overlay.healthScore) {
        if (state) {
          if (meshIsMesh) mesh.material = state.savedOriginal;
          for (const cs of state.childSwaps) {
            cs.mesh.material = cs.savedOriginal;
            cs.overlayMaterial.dispose();
          }
          state.overlayMaterial.dispose();
        }
        const overlayMaterial = makeRulMaterial(overlay.healthScore);
        const savedOriginal = meshIsMesh ? mesh.material : ([] as THREE.Material[]);
        if (meshIsMesh) mesh.material = overlayMaterial;

        const childSwaps: RulSwapState["childSwaps"] = [];
        for (const child of part.childMeshRefs ?? []) {
          const childOverlay = makeRulMaterial(overlay.healthScore);
          childSwaps.push({ mesh: child, overlayMaterial: childOverlay, savedOriginal: child.material });
          child.material = childOverlay;
        }
        rulSwapped.set(uid, {
          overlayMaterial,
          savedOriginal,
          healthScore: overlay.healthScore,
          childSwaps,
        });
      }
    }

    for (const [uid, state] of Array.from(rulSwapped.entries())) {
      if (rulOverlays.has(uid) || highlights.has(uid)) continue;
      const part = partRegistry.get(uid);
      if (part && part.meshRef instanceof THREE.Mesh) {
        (part.meshRef as THREE.Mesh).material = state.savedOriginal;
      }
      for (const cs of state.childSwaps) {
        cs.mesh.material = cs.savedOriginal;
        cs.overlayMaterial.dispose();
      }
      state.overlayMaterial.dispose();
      rulSwapped.delete(uid);
    }

    // ── 2. Apply / refresh swaps for active highlights ────────────
    for (const [uid, hl] of highlights) {
      const part = partRegistry.get(uid);
      if (!part) continue;
      if (part.materialZone === XRAY_BODY_ZONE) continue;
      const mesh = part.meshRef as THREE.Mesh;

      // meshRef may be an Object3D group (glTF parent node) with no .material.
      const meshIsMesh = mesh instanceof THREE.Mesh;

      let state = swapped.get(uid);
      if (!state || state.severity !== hl.severity || state.pulseSpeed !== hl.pulseSpeed) {
        // First time, or severity changed → rebuild highlight material.
        if (state) {
          if (meshIsMesh) mesh.material = state.savedOriginal;
          for (const cs of state.childSwaps) {
            cs.mesh.material = cs.savedOriginal;
            cs.highlightMaterial.dispose();
          }
        }
        const highlightMaterial = makeHighlightMaterial(hl.severity);
        const savedOriginal = meshIsMesh ? mesh.material : ([] as THREE.Material[]);
        if (meshIsMesh) mesh.material = highlightMaterial;

        const childSwaps: SwapState["childSwaps"] = [];
        for (const child of part.childMeshRefs ?? []) {
          const childHl = makeHighlightMaterial(hl.severity);
          childSwaps.push({ mesh: child, highlightMaterial: childHl, savedOriginal: child.material });
          child.material = childHl;
        }
        state = {
          highlightMaterial,
          savedOriginal,
          severity: hl.severity,
          pulseSpeed: hl.pulseSpeed,
          childSwaps,
        };
        swapped.set(uid, state);
      }

      const speed = hl.pulseSpeed || 1.0;
      const pulse = 0.3 + 0.7 * (Math.sin(t * speed * Math.PI) * 0.5 + 0.5);
      state.highlightMaterial.emissiveIntensity = pulse;
      for (const cs of state.childSwaps) {
        cs.highlightMaterial.emissiveIntensity = pulse;
      }
    }

    // ── 3. Restore meshes whose highlight was removed ─────────────
    for (const [uid, state] of Array.from(swapped.entries())) {
      if (highlights.has(uid)) continue;
      const part = partRegistry.get(uid);
      if (part && part.meshRef instanceof THREE.Mesh) {
        (part.meshRef as THREE.Mesh).material = state.savedOriginal;
      }
      for (const cs of state.childSwaps) {
        cs.mesh.material = cs.savedOriginal;
        cs.highlightMaterial.dispose();
      }
      state.highlightMaterial.dispose();
      swapped.delete(uid);
    }

    // ── 4. Selection glow (constant, no pulse) ────────────────────
    // Highlight always wins — clear any selection swap if the selected
    // part is also highlighted, or if the selection target moved.
    const sel = selectionRef.current;
    const rawSelection =
      selectedPartUid && !highlights.has(selectedPartUid) ? selectedPartUid : null;
    const selectedPart = rawSelection ? partRegistry.get(rawSelection) : undefined;
    const wantSelection =
      rawSelection && selectedPart?.materialZone !== XRAY_BODY_ZONE ? rawSelection : null;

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
        if (part && part.meshRef instanceof THREE.Mesh) {
          (part.meshRef as THREE.Mesh).material = state.savedOriginal;
        }
        for (const cs of state.childSwaps) {
          cs.mesh.material = cs.savedOriginal;
          cs.highlightMaterial.dispose();
        }
        state.highlightMaterial.dispose();
      }
      swapped.clear();
      const rulSwapped = rulSwappedRef.current;
      for (const [uid, state] of rulSwapped) {
        const part = partRegistry.get(uid);
        if (part && part.meshRef instanceof THREE.Mesh) {
          (part.meshRef as THREE.Mesh).material = state.savedOriginal;
        }
        for (const cs of state.childSwaps) {
          cs.mesh.material = cs.savedOriginal;
          cs.overlayMaterial.dispose();
        }
        state.overlayMaterial.dispose();
      }
      rulSwapped.clear();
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
