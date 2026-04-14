"use client";

import { Suspense, useCallback, useEffect } from "react";
import { Canvas, type ThreeEvent } from "@react-three/fiber";
import { ContactShadows, Environment, Stats } from "@react-three/drei";
import * as THREE from "three";

import { use3DCommands } from "@/hooks/use3DCommands";
import { sendBridge } from "@/hooks/useBridge";
import { useSceneStore } from "@/store/sceneStore";
import { useSessionStore } from "@/store/sessionStore";

import { CameraController, INITIAL_CAMERA_POS } from "./CameraController";
import { ExplodedView } from "./ExplodedView";
import { PartHighlighter } from "./PartHighlighter";
import { PartTooltip } from "./PartTooltip";
import { VehicleModel } from "./VehicleModel";
import { XRayController } from "./XRayController";

/** Render-null component that drains the 3D command queue from inside <Canvas>. */
function CommandConsumer() {
  use3DCommands();
  return null;
}

/** Fallback shown when no vehicle has been resolved yet. */
function PlaceholderVehicle() {
  return (
    <mesh position={[0, 0, 0]} castShadow receiveShadow>
      <boxGeometry args={[2.4, 1.0, 4.5]} />
      <meshStandardMaterial color="#3b82f6" metalness={0.35} roughness={0.45} />
    </mesh>
  );
}

/** Walk up from the picked mesh until we find a node carrying a part_uid. */
function findPartUid(start: THREE.Object3D | null): string | null {
  let node: THREE.Object3D | null = start;
  while (node) {
    const uid = (node.userData as Record<string, unknown> | undefined)?.part_uid;
    if (typeof uid === "string" && uid.length > 0) return uid;
    node = node.parent;
  }
  return null;
}

export function VehicleScene() {
  const isDev = process.env.NODE_ENV === "development";
  const vehicleId = useSceneStore((s) => s.vehicleId);
  const glbUrl = vehicleId ? `/assets/vehicles/${vehicleId}/vehicle.glb` : null;

  const selectPart = useSceneStore((s) => s.selectPart);
  const setHoveredPart = useSceneStore((s) => s.setHoveredPart);

  // Dev convenience: expose the store on window so technicians (and the
  // manual test plan) can poke `sceneStore.highlightParts(...)` from the
  // browser console. Stripped from production by NODE_ENV check.
  useEffect(() => {
    if (process.env.NODE_ENV !== "development") return;
    const w = window as unknown as { sceneStore?: unknown };
    w.sceneStore = {
      getState: useSceneStore.getState,
      highlightParts: (uids: string[], severity: "info" | "warning" | "critical") =>
        useSceneStore.getState().highlightParts(uids, severity),
      clearHighlights: () => useSceneStore.getState().clearHighlights(),
      selectPart: (uid: string | null) => useSceneStore.getState().selectPart(uid),
      focusPart: (uid: string, zoom?: number) =>
        useSceneStore.getState().focusPart(uid, zoom),
      resetCamera: () => useSceneStore.getState().resetCamera(),
      toggleXrayMode: () => useSceneStore.getState().toggleXrayMode(),
      setExplodedStep: (step: number | null, sequenceId?: string) =>
        useSceneStore.getState().setExplodedStep(step, sequenceId),
      nextExplodeStep: () => useSceneStore.getState().nextExplodeStep(),
      prevExplodeStep: () => useSceneStore.getState().prevExplodeStep(),
      resetExplode: () => useSceneStore.getState().resetExplode(),
    };
  }, []);

  const handlePointerDown = useCallback(
    (event: ThreeEvent<PointerEvent>) => {
      const uid = findPartUid(event.object);
      if (!uid) return;
      event.stopPropagation();

      const part = useSceneStore.getState().partRegistry.get(uid);
      selectPart(uid);
      console.log("[twin] part selected:", uid, part?.displayName);

      const sessionId = useSessionStore.getState().sessionId;
      sendBridge("part_selected", {
        part_uid: uid,
        session_id: sessionId,
        display_name: part?.displayName,
        domain: part?.domain,
        system: part?.system,
        subsystem: part?.subsystem,
        related_dtcs: part?.relatedDtcs ?? [],
        part_number: part?.partNumber,
      }).catch((err) => console.warn("[twin] part_selected send failed:", err));
    },
    [selectPart],
  );

  const handlePointerOver = useCallback(
    (event: ThreeEvent<PointerEvent>) => {
      const uid = findPartUid(event.object);
      if (!uid) return;
      event.stopPropagation();
      setHoveredPart(uid);
    },
    [setHoveredPart],
  );

  const handlePointerOut = useCallback(
    (_event: ThreeEvent<PointerEvent>) => {
      setHoveredPart(null);
    },
    [setHoveredPart],
  );

  return (
    <Canvas
      shadows
      dpr={[1, 2]}
      camera={{ position: [...INITIAL_CAMERA_POS], fov: 50 }}
      gl={{ antialias: true, preserveDrawingBuffer: false }}
    >
      <CommandConsumer />
      <PartHighlighter />
      <XRayController />
      <ExplodedView />

      <color attach="background" args={["#0a0a0a"]} />

      <ambientLight intensity={0.4} />
      <directionalLight
        position={[6, 9, 5]}
        intensity={1.1}
        castShadow
        shadow-mapSize-width={2048}
        shadow-mapSize-height={2048}
      />

      <Suspense fallback={null}>
        <Environment preset="studio" />
      </Suspense>

      <Suspense fallback={null}>
        {glbUrl ? (
          <group
            onPointerDown={handlePointerDown}
            onPointerOver={handlePointerOver}
            onPointerOut={handlePointerOut}
          >
            <VehicleModel url={glbUrl} />
            <PartTooltip />
          </group>
        ) : (
          <PlaceholderVehicle />
        )}
      </Suspense>

      <ContactShadows
        position={[0, -0.51, 0]}
        opacity={0.45}
        scale={12}
        blur={2.4}
        far={4}
      />

      <CameraController />

      {isDev && <Stats />}
    </Canvas>
  );
}
