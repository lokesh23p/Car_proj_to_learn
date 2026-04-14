// xray.glsl — Fresnel-edge transparency for body panels in X-ray mode.
//
// Formula (CLAUDE.md §16):
//   F = pow(1 - |dot(N, V)|, fresnelPower)
//   color   = mix(baseColor, edgeColor, F)
//   opacity = mix(baseOpacity, edgeOpacity, F)
//
// At a face-on view (N · V ≈ 1) the surface is nearly invisible.
// At a grazing angle (N · V ≈ 0) it lights up in edgeColor.
//
// The TypeScript runtime in XRayMaterial.tsx mirrors these strings —
// keep both in sync. Source-of-truth lives here; the .tsx file copies
// these blocks verbatim.

// ─────────────────────────── VERTEX STAGE ────────────────────────────
varying vec3 vNormal;
varying vec3 vViewDir;

void main() {
    vec4 worldPosition = modelMatrix * vec4(position, 1.0);
    vNormal  = normalize(mat3(modelMatrix) * normal);
    vViewDir = normalize(cameraPosition - worldPosition.xyz);
    gl_Position = projectionMatrix * viewMatrix * worldPosition;
}

// ────────────────────────── FRAGMENT STAGE ───────────────────────────
uniform vec3  baseColor;
uniform vec3  edgeColor;
uniform float fresnelPower;   // 2.0 .. 3.0  (default 2.5)
uniform float baseOpacity;    // 0.05 .. 0.20 (default 0.08)
uniform float edgeOpacity;    // 0.50 .. 0.85 (default 0.70)

varying vec3 vNormal;
varying vec3 vViewDir;

void main() {
    float fresnel = pow(1.0 - abs(dot(normalize(vNormal), normalize(vViewDir))), fresnelPower);
    vec3  color   = mix(baseColor,   edgeColor,   fresnel);
    float alpha   = mix(baseOpacity, edgeOpacity, fresnel);
    gl_FragColor  = vec4(color, alpha);
}
