"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { useSessionStore } from "@/store/sessionStore";

const SCAN_TOP    =  1.5;
const SCAN_BOTTOM = -1.5;
const SCAN_SPEED  =  1.5;  // units/sec → ~2 s sweep

const VERT = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

// Gaussian beam: bright tight core + wide soft glow, both fade to 0 at edges.
// AdditiveBlending makes it brighten whatever is behind it — no hard rectangle.
const FRAG = /* glsl */ `
  uniform vec3 uColor;
  varying vec2 vUv;
  void main() {
    float d    = abs(vUv.y - 0.5) * 2.0;    // 0 = center, 1 = edge
    float glow = exp(-d * d * 5.0);          // wide soft envelope
    float core = exp(-d * d * 200.0);        // tight bright line
    float alpha = glow * 0.55 + core;
    vec3  col   = uColor + vec3(core * 0.6); // core bleeds toward white
    gl_FragColor = vec4(col, alpha);
  }
`;

export function ScanPlane() {
  const groupRef     = useRef<THREE.Group>(null);
  const scanProgress = useSessionStore((s) => s.scanProgress);
  const prevProgress = useRef<string | null>(null);
  const [active, setActive] = useState(false);

  const mat = useMemo(
    () =>
      new THREE.ShaderMaterial({
        uniforms: { uColor: { value: new THREE.Color("#00e5ff") } },
        vertexShader: VERT,
        fragmentShader: FRAG,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        side: THREE.DoubleSide,
      }),
    [],
  );

  useEffect(() => () => mat.dispose(), [mat]);

  useEffect(() => {
    if (scanProgress !== null && prevProgress.current === null) {
      if (groupRef.current) groupRef.current.position.y = SCAN_TOP;
      setActive(true);
    }
    prevProgress.current = scanProgress;
  }, [scanProgress]);

  useFrame((_, delta) => {
    if (!active || !groupRef.current) return;
    groupRef.current.position.y -= delta * SCAN_SPEED;
    if (groupRef.current.position.y < SCAN_BOTTOM) {
      setActive(false);
    }
  });

  if (!active) return null;

  return (
    <group ref={groupRef} position={[0, SCAN_TOP, 0]}>
      {/* Wide plane — shader fades alpha to 0 at top/bottom edges */}
      <mesh material={mat}>
        <planeGeometry args={[4.5, 1.2]} />
      </mesh>
    </group>
  );
}
