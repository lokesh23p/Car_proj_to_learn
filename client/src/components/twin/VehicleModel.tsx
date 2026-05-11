"use client";

import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { useGLTF } from "@react-three/drei";
import * as THREE from "three";

import { useSceneStore, type PartEntry } from "@/store/sceneStore";

import { patchXrayBodyPointerRaycasts } from "./partMeshes";
import { fitVehicleInViewportRing } from "./vehicleFitInRing";

interface VehicleModelProps {
  url: string;
}

/** Best-effort JSON parse — Blender custom props arrive as strings, not arrays. */
function parseStringList(raw: unknown): string[] | undefined {
  if (Array.isArray(raw)) return raw.map(String);
  if (typeof raw !== "string" || raw.length === 0) return undefined;
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.map(String) : undefined;
  } catch {
    return undefined;
  }
}

function buildPartRegistry(root: THREE.Object3D): Map<string, PartEntry> {
  const registry = new Map<string, PartEntry>();

  root.traverse((obj) => {
    const data = obj.userData as Record<string, unknown> | undefined;
    if (!data || typeof data.part_uid !== "string") return;
    // Register both THREE.Mesh and Object3D nodes with part_uid.
    // In glTF, complex parts are often Object3D groups whose part_uid lives on
    // the parent node; the renderable geometry is in child Meshes (childMeshRefs).

    if (obj instanceof THREE.Mesh) {
      const sourceMaterial = Array.isArray(obj.material) ? obj.material[0] : obj.material;
      if (sourceMaterial) {
        obj.userData.__originalMaterial = sourceMaterial.clone();
      }
    }
    obj.userData.__originalPosition = obj.position.clone();

    const entry: PartEntry = {
      partUid: data.part_uid as string,
      displayName: (data.display_name as string) ?? (data.part_uid as string),
      domain: (data.domain as string) ?? "",
      system: (data.system as string) ?? "",
      subsystem: (data.subsystem as string) ?? "",
      relatedDtcs: parseStringList(data.related_dtcs) ?? [],
      partNumber: typeof data.part_number === "string" ? data.part_number : undefined,
      relatedPids: parseStringList(data.related_pids),
      connectedParts: parseStringList(data.connected_parts),
      disassemblyGroup:
        typeof data.disassembly_group === "string" ? data.disassembly_group : undefined,
      torqueSpec:
        typeof data.torque_spec === "number"
          ? data.torque_spec
          : typeof data.torque_spec === "string"
            ? Number(data.torque_spec)
            : undefined,
      materialZone:
        typeof data.material_zone === "string" ? data.material_zone : undefined,
      meshRef: obj,
      originalPosition: [obj.position.x, obj.position.y, obj.position.z],
    };

    const childMeshRefs: THREE.Mesh[] = [];
    obj.traverse((child) => {
      if (child === obj) return;
      if (!(child instanceof THREE.Mesh)) return;
      const cd = child.userData as Record<string, unknown> | undefined;
      if (cd && typeof cd.part_uid === "string") return;

      const childSrc = Array.isArray(child.material) ? child.material[0] : child.material;
      if (childSrc) child.userData.__originalMaterial = childSrc.clone();
      child.userData.__originalPosition = child.position.clone();
      childMeshRefs.push(child);
    });
    entry.childMeshRefs = childMeshRefs.length > 0 ? childMeshRefs : undefined;

    registry.set(entry.partUid, entry);
  });

  return registry;
}

export function VehicleModel({ url }: VehicleModelProps) {
  const { scene } = useGLTF(url);
  const setPartRegistry = useSceneStore((s) => s.setPartRegistry);
  const fitGroupRef = useRef<THREE.Group>(null);

  const registry = useMemo(() => buildPartRegistry(scene), [scene]);

  useLayoutEffect(() => {
    const g = fitGroupRef.current;
    if (!g) return;
    fitVehicleInViewportRing(g, scene);
  }, [scene]);

  useEffect(() => {
    setPartRegistry(registry);
    const restoreXrayBodyRaycasts = patchXrayBodyPointerRaycasts(registry);
    console.log(`Part registry built: ${registry.size} parts`);
    return () => {
      restoreXrayBodyRaycasts();
    };
  }, [registry, setPartRegistry]);

  // return <primitive object={scene} />;

  return (
    <group rotation={[0, Math.PI, 0]} position={[0, 0, 0]} scale={1}>
      <group ref={fitGroupRef}>
        <primitive object={scene} />
      </group>
    </group>
  );

}
