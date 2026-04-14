// highlightPulse.glsl — GPU-side emissive pulse shader.
//
// An alternative to the JS-driven pulse in PartHighlighter (which mutates
// material.emissiveIntensity each frame). Use this when you need many
// parts pulsing simultaneously and don't want the per-frame JS cost.
//
// Formula (CLAUDE.md §16):
//   pulse    = 0.3 + 0.7 * (sin(time * pulseSpeed * PI) * 0.5 + 0.5)
//   emissive = glowColor * pulse
//
// Mirror this file's GLSL when wiring it into a ShaderMaterial.

// ─────────────────────────── VERTEX STAGE ────────────────────────────
varying vec3 vNormal;

void main() {
    vNormal = normalize(mat3(modelMatrix) * normal);
    gl_Position = projectionMatrix * viewMatrix * modelMatrix * vec4(position, 1.0);
}

// ────────────────────────── FRAGMENT STAGE ───────────────────────────
uniform vec3  baseColor;
uniform vec3  glowColor;
uniform float pulseSpeed;   // Hz multiplier; sin uses time * speed * PI
uniform float time;

varying vec3 vNormal;

const float PI = 3.14159265359;

void main() {
    float pulse = 0.3 + 0.7 * (sin(time * pulseSpeed * PI) * 0.5 + 0.5);
    vec3 emissive = glowColor * pulse;

    // Cheap directional shading so the part still reads as 3D.
    float lambert = max(dot(normalize(vNormal), vec3(0.3, 0.8, 0.5)), 0.0);
    vec3 lit = baseColor * (0.4 + 0.6 * lambert);

    gl_FragColor = vec4(lit + emissive, 1.0);
}
