// cutaway.glsl — clip-plane cross-section with edge fade.
//
// Bonus shader for cross-section views (e.g. show interior of a cylinder
// head). Discards fragments behind a world-space plane, with a soft fade
// band so the cut edge isn't aliased.
//
// clipPlane.xyz = plane normal (unit vector)
// clipPlane.w   = plane offset (distance from origin along the normal)
// fadeDistance  = width of the soft band on the visible side
//
// A fragment is kept iff dot(worldPos, clipPlane.xyz) - clipPlane.w >= -fadeDistance.

// ─────────────────────────── VERTEX STAGE ────────────────────────────
varying vec3 vWorldPosition;
varying vec3 vNormal;

void main() {
    vec4 worldPosition = modelMatrix * vec4(position, 1.0);
    vWorldPosition = worldPosition.xyz;
    vNormal = normalize(mat3(modelMatrix) * normal);
    gl_Position = projectionMatrix * viewMatrix * worldPosition;
}

// ────────────────────────── FRAGMENT STAGE ───────────────────────────
uniform vec4  clipPlane;       // xyz = normal, w = offset
uniform float fadeDistance;    // soft band width (world units)
uniform vec3  baseColor;
uniform vec3  cutEdgeColor;

varying vec3 vWorldPosition;
varying vec3 vNormal;

void main() {
    float signedDistance = dot(vWorldPosition, clipPlane.xyz) - clipPlane.w;

    if (signedDistance < -fadeDistance) discard;

    // Fade band: 0 at the cut, 1 fully behind the plane (visible side).
    float fade = clamp(signedDistance / fadeDistance, -1.0, 1.0) * 0.5 + 0.5;

    float lambert = max(dot(normalize(vNormal), vec3(0.3, 0.8, 0.5)), 0.0);
    vec3 lit = baseColor * (0.4 + 0.6 * lambert);

    vec3 color = mix(cutEdgeColor, lit, fade);
    gl_FragColor = vec4(color, 1.0);
}
