"use client";

import { useEffect, useRef } from "react";
import * as THREE from "three";

import { useSceneStore } from "@/store/sceneStore";

import { createXRayMaterial } from "./XRayMaterial";

interface XRaySwap {
  /** What we replaced the original mesh material with. */
  applied: THREE.Material;
  /** The original material reference, to restore on toggle-off. */
  original: THREE.Material | THREE.Material[];
}

const OPAQUE_INTERNAL_OPACITY = 0.85;

/** Build the slightly-translucent override for `opaque_internal` parts. */
function makeOpaqueInternalMaterial(base: THREE.Material): THREE.Material {
  if (base instanceof THREE.MeshStandardMaterial) {
    const clone = base.clone();
    clone.transparent = true;
    clone.opacity = OPAQUE_INTERNAL_OPACITY;
    clone.depthWrite = false;
    clone.needsUpdate = true;
    return clone;
  }
  // Fallback for unknown material types — wrap in a standard material.
  return new THREE.MeshStandardMaterial({
    color: new THREE.Color("#cccccc"),
    transparent: true,
    opacity: OPAQUE_INTERNAL_OPACITY,
    depthWrite: false,
  });
}

/**
 * XRayController — applies / restores X-ray materials based on
 * `sceneStore.xrayMode` and each part's `material_zone`.
 *
 * Render-null. Mount inside <Canvas>. Driven by useEffect, not useFrame —
 * the swap only fires when the toggle flips, not every frame.
 *
 * Zone routing:
 *   xray_body         → ShaderMaterial with Fresnel transparency
 *   opaque_internal   → cloned StandardMaterial @ opacity 0.85
 *   highlight_target  → untouched (PartHighlighter owns this slot)
 *   (unset)           → untouched
 */
export function XRayController() {
  const xrayMode = useSceneStore((s) => s.xrayMode);
  const partRegistry = useSceneStore((s) => s.partRegistry);
  const swapsRef = useRef<Map<string, XRaySwap>>(new Map());

  useEffect(() => {
    const swaps = swapsRef.current;

    if (xrayMode) {
      for (const [uid, part] of partRegistry) {
        if (swaps.has(uid)) continue;
        const zone = part.materialZone;
        if (zone !== "xray_body" && zone !== "opaque_internal") continue;

        const mesh = part.meshRef as THREE.Mesh;
        const baseMat = Array.isArray(mesh.material) ? mesh.material[0] : mesh.material;
        if (!baseMat) continue;

        const applied =
          zone === "xray_body"
            ? createXRayMaterial()
            : makeOpaqueInternalMaterial(baseMat);

        swaps.set(uid, { applied, original: mesh.material });
        mesh.material = applied;
      }
    } else {
      for (const [uid, swap] of swaps) {
        const part = partRegistry.get(uid);
        if (part) {
          (part.meshRef as THREE.Mesh).material = swap.original;
        }
        swap.applied.dispose();
      }
      swaps.clear();
    }
  }, [xrayMode, partRegistry]);

  // Cleanup on unmount: always restore.
  useEffect(() => {
    const swaps = swapsRef.current;
    return () => {
      const reg = useSceneStore.getState().partRegistry;
      for (const [uid, swap] of swaps) {
        const part = reg.get(uid);
        if (part) {
          (part.meshRef as THREE.Mesh).material = swap.original;
        }
        swap.applied.dispose();
      }
      swaps.clear();
    };
  }, []);

  return null;
}
