"use client";

import { useEffect, useMemo } from "react";
import { useGLTF } from "@react-three/drei";
import * as THREE from "three";

import { useSceneStore, type PartEntry } from "@/store/sceneStore";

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
    if (!(obj instanceof THREE.Mesh)) return;

    // Cache the source material clone so highlight swaps can restore it.
    const sourceMaterial = Array.isArray(obj.material) ? obj.material[0] : obj.material;
    if (sourceMaterial) {
      obj.userData.__originalMaterial = sourceMaterial.clone();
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

    registry.set(entry.partUid, entry);
  });

  return registry;
}

export function VehicleModel({ url }: VehicleModelProps) {
  const { scene } = useGLTF(url);
  const setPartRegistry = useSceneStore((s) => s.setPartRegistry);

  const registry = useMemo(() => buildPartRegistry(scene), [scene]);

  useEffect(() => {
    setPartRegistry(registry);
    console.log(`Part registry built: ${registry.size} parts`);
  }, [registry, setPartRegistry]);

  return <primitive object={scene} />;
}
