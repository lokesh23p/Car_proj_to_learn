import * as THREE from "three";

import type { PartEntry } from "@/store/sceneStore";

/** glTF `material_zone` for outer shell — X-ray Fresnel; non-interactive for picking. */
export const XRAY_BODY_ZONE = "xray_body";

/** glTF `material_zone` for internal opaque geometry in X-ray mode. */
export const OPAQUE_INTERNAL_ZONE = "opaque_internal";

const PICK_RAYCAST_KEY = "__pickRaycast";

/** Meshes that render this part (same rule as PartHighlighter / XRayController). */
export function collectPartMeshes(part: PartEntry): THREE.Mesh[] {
  const meshes: THREE.Mesh[] = [];
  if (part.meshRef instanceof THREE.Mesh) meshes.push(part.meshRef);
  for (const child of part.childMeshRefs ?? []) meshes.push(child);
  return meshes;
}

function noopRaycast(_raycaster: THREE.Raycaster, _intersects: THREE.Intersection[]): void {}

/**
 * Makes `xray_body` shell meshes invisible to the raycaster so pointer events
 * hit internal geometry behind them. Returns a restore function for cleanup.
 */
export function patchXrayBodyPointerRaycasts(registry: Map<string, PartEntry>): () => void {
  const patched: THREE.Mesh[] = [];
  for (const part of registry.values()) {
    if (part.materialZone !== XRAY_BODY_ZONE) continue;
    for (const mesh of collectPartMeshes(part)) {
      if (PICK_RAYCAST_KEY in mesh.userData) continue;
      mesh.userData[PICK_RAYCAST_KEY] = mesh.raycast;
      mesh.raycast = noopRaycast;
      patched.push(mesh);
    }
  }
  return () => {
    for (const mesh of patched) {
      const saved = mesh.userData[PICK_RAYCAST_KEY];
      if (typeof saved === "function") mesh.raycast = saved;
      delete mesh.userData[PICK_RAYCAST_KEY];
    }
  };
}
