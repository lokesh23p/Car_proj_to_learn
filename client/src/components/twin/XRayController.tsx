"use client";

import { useEffect, useRef } from "react";
import * as THREE from "three";

import { useSceneStore } from "@/store/sceneStore";

import { createXRayMaterial } from "./XRayMaterial";
import { OPAQUE_INTERNAL_ZONE, XRAY_BODY_ZONE } from "./partMeshes";

interface XRaySwap {
  // Optional: undefined when meshRef is an Object3D group with no material.
  applied?: THREE.Material;
  original?: THREE.Material | THREE.Material[];
  childSwaps: Array<{
    mesh: THREE.Mesh;
    applied: THREE.Material;
    original: THREE.Material | THREE.Material[];
  }>;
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
        if (zone !== XRAY_BODY_ZONE && zone !== OPAQUE_INTERNAL_ZONE) continue;

        const meshObj = part.meshRef as THREE.Mesh;
        const isMesh = meshObj instanceof THREE.Mesh;
        const baseMat = isMesh
          ? (Array.isArray(meshObj.material) ? meshObj.material[0] : meshObj.material)
          : null;

        // If the registered node has no material and no child meshes, skip.
        if (!baseMat && !part.childMeshRefs?.length) continue;

        let applied: THREE.Material | undefined;
        let originalMat: THREE.Material | THREE.Material[] | undefined;
        if (baseMat) {
          applied =
            zone === XRAY_BODY_ZONE
              ? createXRayMaterial()
              : makeOpaqueInternalMaterial(baseMat);
          originalMat = meshObj.material;
          meshObj.material = applied;
        }

        const childSwaps: XRaySwap["childSwaps"] = [];
        for (const child of part.childMeshRefs ?? []) {
          const childBase = Array.isArray(child.material) ? child.material[0] : child.material;
          if (!childBase) continue;
          const childApplied =
            zone === XRAY_BODY_ZONE
              ? createXRayMaterial()
              : makeOpaqueInternalMaterial(childBase);
          childSwaps.push({ mesh: child, applied: childApplied, original: child.material });
          child.material = childApplied;
        }
        swaps.set(uid, { applied, original: originalMat, childSwaps });
      }
    } else {
      for (const [uid, swap] of swaps) {
        if (swap.applied) {
          const part = partRegistry.get(uid);
          if (part && part.meshRef instanceof THREE.Mesh) {
            (part.meshRef as THREE.Mesh).material = swap.original!;
          }
          swap.applied.dispose();
        }
        for (const cs of swap.childSwaps) {
          cs.mesh.material = cs.original;
          cs.applied.dispose();
        }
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
        if (swap.applied) {
          const part = reg.get(uid);
          if (part && part.meshRef instanceof THREE.Mesh) {
            (part.meshRef as THREE.Mesh).material = swap.original!;
          }
          swap.applied.dispose();
        }
        for (const cs of swap.childSwaps) {
          cs.mesh.material = cs.original;
          cs.applied.dispose();
        }
      }
      swaps.clear();
    };
  }, []);

  return null;
}
