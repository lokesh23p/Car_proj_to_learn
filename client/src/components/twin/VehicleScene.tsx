"use client";

import { Suspense, useCallback, useEffect, useMemo } from "react";
import { Canvas, type ThreeEvent } from "@react-three/fiber";
import { ContactShadows, Environment, Stats, Grid } from "@react-three/drei";
import * as THREE from "three";

import { use3DCommands } from "@/hooks/use3DCommands";
import { sendBridge } from "@/hooks/useBridge";
import { useSceneStore } from "@/store/sceneStore";
import { useSessionStore } from "@/store/sessionStore";
import { surfaceTokens } from "@/styles/tokens";

import { CameraController, INITIAL_CAMERA_POS } from "./CameraController";
import { ExplodedView } from "./ExplodedView";
import { PartHighlighter } from "./PartHighlighter";
import { PartTooltip } from "./PartTooltip";
import { ScanPlane } from "./ScanPlane";
import { HudVehicleRing } from "./HudVehicleRing";
import { VehicleModel } from "./VehicleModel";
import { XRayController } from "./XRayController";
import { XRAY_BODY_ZONE } from "./partMeshes";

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

function ShowroomContactPool() {
  const texture = useMemo(() => {
    const size = 512;
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      const gradient = ctx.createRadialGradient(
        size / 2,
        size / 2,
        size * 0.04,
        size / 2,
        size / 2,
        size * 0.5,
      );
      gradient.addColorStop(0, "rgba(44, 55, 66, 0.48)");
      gradient.addColorStop(0.42, "rgba(31, 39, 48, 0.26)");
      gradient.addColorStop(0.72, "rgba(18, 22, 27, 0.12)");
      gradient.addColorStop(1, "rgba(11, 13, 16, 0)");
      ctx.fillStyle = gradient;
      ctx.fillRect(0, 0, size, size);
    }
    const map = new THREE.CanvasTexture(canvas);
    map.colorSpace = THREE.SRGBColorSpace;
    map.needsUpdate = true;
    return map;
  }, []);

  return (
    <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.565, 0]} renderOrder={-1}>
      <planeGeometry args={[9.5, 7]} />
      <meshBasicMaterial
        alphaMap={texture}
        color={surfaceTokens.elevated}
        depthWrite={false}
        opacity={0.85}
        transparent
      />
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
  const vin = useSessionStore((s) => s.vin);
  const isGhostMode = !vin || vin === "MANUAL";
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
      requestCameraDolly: (d: number) => useSceneStore.getState().requestCameraDolly(d),
      requestCameraRotateAzimuth: (d: number) =>
        useSceneStore.getState().requestCameraRotateAzimuth(d),
    };
  }, []);

  const handlePointerDown = useCallback(
    (event: ThreeEvent<PointerEvent>) => {
      const uid = findPartUid(event.object);
      if (!uid) return;
      const part = useSceneStore.getState().partRegistry.get(uid);
      if (part?.materialZone === XRAY_BODY_ZONE) return;
      event.stopPropagation();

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
      const part = useSceneStore.getState().partRegistry.get(uid);
      if (part?.materialZone === XRAY_BODY_ZONE) return;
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
    <HudVehicleRing>
      <Canvas
        className="h-full min-h-0 w-full min-w-0"
        style={{ backgroundColor: surfaceTokens.raised }}
        shadows
        dpr={[1, 2]}
        camera={{ position: [...INITIAL_CAMERA_POS], fov: 50 }}
        gl={{
          antialias: true,
          preserveDrawingBuffer: false,
          alpha: false,
        }}
        onCreated={({ gl }) => {
          gl.setClearColor(surfaceTokens.raised, 1);
          gl.shadowMap.type = THREE.PCFSoftShadowMap;
        }}
      >
      <CommandConsumer />
      <PartHighlighter />
      <XRayController />
      <ExplodedView />

      <color attach="background" args={[surfaceTokens.raised]} />

      <hemisphereLight args={["#d7e7ff", surfaceTokens.raised, isGhostMode ? 0.28 : 0.55]} />
      <ambientLight intensity={isGhostMode ? 0.22 : 0.5} />
      <directionalLight
        position={[5, 7, 6]}
        intensity={isGhostMode ? 1.8 : 4.25}
        castShadow
        shadow-bias={-0.00008}
        shadow-camera-left={-5}
        shadow-camera-right={5}
        shadow-camera-top={5}
        shadow-camera-bottom={-5}
        shadow-camera-near={0.5}
        shadow-camera-far={18}
        shadow-mapSize-width={4096}
        shadow-mapSize-height={4096}
        shadow-normalBias={0.03}
        shadow-radius={5}
      />
      <directionalLight position={[-4, 3, -5]} intensity={isGhostMode ? 0.2 : 0.35} color="#7dd3fc" />
      <rectAreaLight
        color="#ffffff"
        height={3.5}
        intensity={5.8}
        position={[0, 4.5, 4.5]}
        rotation={[-Math.PI / 3, 0, 0]}
        width={7}
      />

      <Suspense fallback={null}>
        <Environment
          preset="sunset"
          resolution={1024}
          blur={0.3}
          background={false}
        />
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

      <ShowroomContactPool />

      <ContactShadows
        position={[0, -0.54, 0]}
        opacity={0.42}
        scale={8}
        blur={3.6}
        far={3}
      />

      <CameraController />

      <Grid
        position={[0, -0.501, 0]}
        args={[30, 30]}
        cellSize={0.6}
        cellThickness={0.5}
        cellColor="#1a2a2a"
        sectionSize={3}
        sectionThickness={1}
        sectionColor="#0a3a3a"
        fadeDistance={25}
        fadeStrength={1}
        followCamera={false}
      />

      {/* <ScanPlane /> */}

      {/* {isDev && <Stats />} */}
      </Canvas>
    </HudVehicleRing>
  );
}
