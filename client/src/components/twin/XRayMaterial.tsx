"use client";

import * as THREE from "three";

/**
 * XRayMaterial — Fresnel transparency material for body panels.
 *
 * Source GLSL lives in ./shaders/xray.glsl — the strings below mirror that
 * file. If you edit the formula, edit both. Tested with three r170+.
 *
 * Why a class factory and not the drei `shaderMaterial` JSX helper:
 * we need to construct an instance imperatively from XRayController
 * (we're swapping `mesh.material =` from a useEffect, not rendering JSX).
 */

// ─────────────────────────── shader source ───────────────────────────
// Mirror of client/src/components/twin/shaders/xray.glsl

const XRAY_VERTEX_SHADER = /* glsl */ `
varying vec3 vNormal;
varying vec3 vViewDir;

void main() {
    vec4 worldPosition = modelMatrix * vec4(position, 1.0);
    vNormal  = normalize(mat3(modelMatrix) * normal);
    vViewDir = normalize(cameraPosition - worldPosition.xyz);
    gl_Position = projectionMatrix * viewMatrix * worldPosition;
}
`;

const XRAY_FRAGMENT_SHADER = /* glsl */ `
uniform vec3  baseColor;
uniform vec3  edgeColor;
uniform float fresnelPower;
uniform float baseOpacity;
uniform float edgeOpacity;

varying vec3 vNormal;
varying vec3 vViewDir;

void main() {
    float fresnel = pow(1.0 - abs(dot(normalize(vNormal), normalize(vViewDir))), fresnelPower);
    vec3  color   = mix(baseColor,   edgeColor,   fresnel);
    float alpha   = mix(baseOpacity, edgeOpacity, fresnel);
    gl_FragColor  = vec4(color, alpha);
}
`;

// ────────────────────────────── defaults ─────────────────────────────

export interface XRayMaterialOptions {
  baseColor?: THREE.ColorRepresentation;
  edgeColor?: THREE.ColorRepresentation;
  fresnelPower?: number;
  baseOpacity?: number;
  edgeOpacity?: number;
}

export const XRAY_DEFAULTS: Required<XRayMaterialOptions> = {
  baseColor: "#9ddaf7", // light blue body wash
  // baseColor: "#0ea5e9", // light blue body wash
  edgeColor: "#ffffff", // bright cyan edge
  // edgeColor: "#22d3ee", // bright cyan edge
  fresnelPower: 2.5,
  baseOpacity: 0.08,
  edgeOpacity: 0.7,
};

/** Build a fresh ShaderMaterial instance configured for X-ray rendering. */
export function createXRayMaterial(opts: XRayMaterialOptions = {}): THREE.ShaderMaterial {
  const merged = { ...XRAY_DEFAULTS, ...opts };
  return new THREE.ShaderMaterial({
    uniforms: {
      baseColor: { value: new THREE.Color(merged.baseColor) },
      edgeColor: { value: new THREE.Color(merged.edgeColor) },
      fresnelPower: { value: merged.fresnelPower },
      baseOpacity: { value: merged.baseOpacity },
      edgeOpacity: { value: merged.edgeOpacity },
    },
    vertexShader: XRAY_VERTEX_SHADER,
    fragmentShader: XRAY_FRAGMENT_SHADER,
    transparent: true,
    side: THREE.DoubleSide,
    depthWrite: false,
    blending: THREE.NormalBlending,
  });
}

/**
 * JSX wrapper for the material — handy when authoring a one-off mesh in
 * tsx land, e.g. `<mesh><boxGeometry/><XRayMaterial /></mesh>`. The
 * controller path uses `createXRayMaterial()` directly instead.
 */
export function XRayMaterial(props: XRayMaterialOptions) {
  const merged = { ...XRAY_DEFAULTS, ...props };
  const uniforms = {
    baseColor: { value: new THREE.Color(merged.baseColor) },
    edgeColor: { value: new THREE.Color(merged.edgeColor) },
    fresnelPower: { value: merged.fresnelPower },
    baseOpacity: { value: merged.baseOpacity },
    edgeOpacity: { value: merged.edgeOpacity },
  };
  return (
    <shaderMaterial
      uniforms={uniforms}
      vertexShader={XRAY_VERTEX_SHADER}
      fragmentShader={XRAY_FRAGMENT_SHADER}
      transparent
      side={THREE.DoubleSide}
      depthWrite={false}
    />
  );
}
