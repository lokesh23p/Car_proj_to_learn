"use client";

import { Suspense } from "react";
import { Canvas } from "@react-three/fiber";
import {
  ContactShadows,
  Environment,
  OrbitControls,
  Stats,
} from "@react-three/drei";
import { use3DCommands } from "@/hooks/use3DCommands";

/** Render-null component that drains the 3D command queue from inside <Canvas>. */
function CommandConsumer() {
  use3DCommands();
  return null;
}

/** Placeholder vehicle until the GLB loader is wired in Phase 2. */
function PlaceholderVehicle() {
  return (
    <mesh position={[0, 0, 0]} castShadow receiveShadow>
      <boxGeometry args={[2.4, 1.0, 4.5]} />
      <meshStandardMaterial color="#3b82f6" metalness={0.35} roughness={0.45} />
    </mesh>
  );
}

export function VehicleScene() {
  const isDev = process.env.NODE_ENV === "development";

  return (
    <Canvas
      shadows
      dpr={[1, 2]}
      camera={{ position: [5, 3.5, 6], fov: 50 }}
      gl={{ antialias: true, preserveDrawingBuffer: false }}
    >
      <CommandConsumer />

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
        <PlaceholderVehicle />
      </Suspense>

      <ContactShadows
        position={[0, -0.51, 0]}
        opacity={0.45}
        scale={12}
        blur={2.4}
        far={4}
      />

      <OrbitControls enableDamping dampingFactor={0.08} />

      {isDev && <Stats />}
    </Canvas>
  );
}
