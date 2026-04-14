---
name: r3f-twin
description: >
  React Three Fiber patterns for the AutoDiag 3D digital twin. Load this skill
  when working on anything under client/src/components/twin/, the part
  registry, GLB loading, highlight/X-ray/cutaway shaders, fly-to-part camera
  control, or exploded-view animation. Covers the data flow from Blender
  custom properties → glTF extras → userData → registry, and how the backend
  drives the scene through engine-agnostic JSON-RPC commands.
---

# r3f-twin — 3D Digital Twin Patterns

## When to use this skill

Working on any of:

- `client/src/components/twin/**`
- `client/src/store/sceneStore.ts`
- `client/src/hooks/use3DCommands.ts`
- `client/public/assets/vehicles/**` (GLB or metadata)
- Any new BE→Client `highlight_part` / `focus_part` / `explode_*` command

## Architecture in one diagram

```
┌─────────────┐  highlight_parts        ┌──────────────────┐
│  Backend    │ ─────────────────────►  │  sceneStore      │
│  (LangGraph)│  focus_part             │  (zustand)       │
│             │  explode_to_part        │                  │
└─────────────┘                         └────────┬─────────┘
                                                 │ subscribes
                                                 ▼
                                        ┌──────────────────┐
                                        │ use3DCommands()  │
                                        └────────┬─────────┘
                                                 │ drives
                                                 ▼
                                        ┌──────────────────┐
                                        │ VehicleScene     │
                                        │  ├─ VehicleModel │
                                        │  │   └─ PartMesh │
                                        │  ├─ Camera Ctrl  │
                                        │  └─ ExplodedView │
                                        └──────────────────┘
```

The backend never knows about Three.js. It emits abstract part references
(`part_uid`) and the client resolves them to `THREE.Object3D` via the
**part registry**.

## Custom properties schema (mirror of Blender pipeline)

Every mesh in the GLB carries these `userData` keys, set in Blender as
custom properties and preserved by glTF export:

| Key                | Type   | Required | Notes                                      |
|--------------------|--------|----------|--------------------------------------------|
| `part_uid`         | string | ✓        | `DOMAIN.SYSTEM.SUBSYSTEM.ASSY.COMP.INST`   |
| `display_name`     | string | ✓        | Human label shown in tooltips              |
| `domain`           | string | ✓        | `PWR` / `CHS` / `BDY` / `ELE` / `HVAC` …   |
| `system`           | string | ✓        | e.g. `ENG`, `BRAKE`, `STEER`               |
| `subsystem`        | string | ✓        | e.g. `IGN`, `FUEL`, `COOL`                 |
| `related_dtcs`     | string | ✓        | JSON-stringified `string[]`                |
| `part_number`      | string |          | OEM part number                            |
| `related_pids`     | string |          | JSON-stringified `string[]`                |
| `connected_parts`  | string |          | JSON-stringified `part_uid[]`              |
| `disassembly_group`| string |          | Used by ExplodedView                       |
| `torque_spec`      | number |          | Nm                                         |
| `material_zone`    | string |          | For X-ray/cutaway grouping                 |

> JSON-stringified fields are required because glTF extras only store
> primitives. Always parse on read, never trust the shape — wrap in
> `safeParseJSON(value, ZodSchema)`.

## Data flow: Blender → registry

```
Blender obj['part_uid']
        │ glTF export (Custom Properties ENABLED)
        ▼
node.extras.part_uid     (in .glb file)
        │ useGLTF / GLTFLoader
        ▼
mesh.userData.part_uid   (in scene graph)
        │ buildPartRegistry()
        ▼
Map<part_uid, PartEntry> (in sceneStore)
```

## Core types (single source of truth)

```ts
// client/src/types/twin.ts
import { z } from "zod";

export const partEntrySchema = z.object({
  partUid: z.string().regex(/^[A-Z]+(\.[A-Z0-9]+){5}$/),
  displayName: z.string(),
  domain: z.string(),
  system: z.string(),
  subsystem: z.string(),
  relatedDtcs: z.array(z.string()),
  partNumber: z.string().optional(),
  relatedPids: z.array(z.string()).optional(),
  connectedParts: z.array(z.string()).optional(),
  disassemblyGroup: z.string().optional(),
  torqueSpec: z.number().optional(),
  materialZone: z.string().optional(),
  // runtime — not from GLB
  meshRef: z.any(),                // THREE.Mesh
  originalPosition: z.tuple([z.number(), z.number(), z.number()]),
});
export type PartEntry = z.infer<typeof partEntrySchema>;

export const highlightSeverity = z.enum(["info", "warning", "critical"]);
export type HighlightSeverity = z.infer<typeof highlightSeverity>;
```

## Pattern 1 — GLB loading via useGLTF

```tsx
// VehicleModel.tsx
import { useGLTF } from "@react-three/drei";
import { useEffect } from "react";
import { useSceneStore } from "@/store/sceneStore";

export function VehicleModel({ url }: { url: string }) {
  const { scene } = useGLTF(url);
  const setRegistry = useSceneStore((s) => s.setPartRegistry);

  useEffect(() => {
    const registry = buildPartRegistry(scene);
    setRegistry(registry);
  }, [scene, setRegistry]);

  return <primitive object={scene} />;
}

useGLTF.preload("/assets/vehicles/generic_sedan/vehicle.glb");
```

## Pattern 2 — Part registry builder

```ts
function buildPartRegistry(root: THREE.Object3D): Map<string, PartEntry> {
  const registry = new Map<string, PartEntry>();
  root.traverse((node) => {
    if (!(node as THREE.Mesh).isMesh) return;
    const ud = node.userData;
    if (!ud.part_uid) return;                 // untagged decoration
    const parsed = partEntrySchema.safeParse({
      partUid: ud.part_uid,
      displayName: ud.display_name ?? ud.part_uid,
      domain: ud.domain,
      system: ud.system,
      subsystem: ud.subsystem,
      relatedDtcs: safeJSON<string[]>(ud.related_dtcs, []),
      partNumber: ud.part_number,
      relatedPids: safeJSON<string[]>(ud.related_pids, undefined),
      connectedParts: safeJSON<string[]>(ud.connected_parts, undefined),
      disassemblyGroup: ud.disassembly_group,
      torqueSpec: ud.torque_spec,
      materialZone: ud.material_zone,
      meshRef: node,
      originalPosition: node.position.toArray(),
    });
    if (parsed.success) registry.set(parsed.data.partUid, parsed.data);
    else console.warn(`[registry] dropped ${ud.part_uid}`, parsed.error);
  });
  return registry;
}
```

## Pattern 3 — Fresnel X-ray shader

GLSL formula: `F = (1 - |dot(N, V)|)^p`, p in [2.0, 3.0].

```glsl
// client/src/components/twin/shaders/xray.glsl
varying vec3 vNormal;
varying vec3 vViewDir;

void main_vert() {
  vNormal  = normalize(normalMatrix * normal);
  vViewDir = normalize(-(modelViewMatrix * vec4(position, 1.0)).xyz);
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}

uniform vec3  uColor;
uniform float uPower;        // 2.0 .. 3.0
uniform float uOpacity;      // 0.15 .. 0.6

void main_frag() {
  float fresnel = pow(1.0 - abs(dot(vNormal, vViewDir)), uPower);
  gl_FragColor  = vec4(uColor, fresnel * uOpacity);
}
```

Wrap in a `shaderMaterial` from drei; set `transparent: true`,
`depthWrite: false`, `blending: AdditiveBlending` for the see-through look.

## Pattern 4 — Highlight pulse material

```ts
// PartMesh.tsx  — emissive pulse
useFrame(({ clock }) => {
  if (!highlight) return;
  const t = clock.getElapsedTime();
  const pulse = 0.3 + 0.7 * (Math.sin(t * highlight.pulseSpeed * Math.PI) * 0.5 + 0.5);
  (mesh.current.material as THREE.MeshStandardMaterial).emissiveIntensity = pulse;
});
```

Severity → color map:

```ts
export const SEVERITY_COLORS: Record<HighlightSeverity, string> = {
  info:     "#3b82f6",
  warning:  "#f59e0b",
  critical: "#ef4444",
};
```

## Pattern 5 — Fly-to-part camera

```tsx
// CameraController.tsx
import { useThree } from "@react-three/fiber";
import { useSpring } from "@react-spring/three";
import { Box3, Vector3 } from "three";

export function flyToPart(part: PartEntry, camera: THREE.Camera, controls: any) {
  const box = new Box3().setFromObject(part.meshRef);
  const center = box.getCenter(new Vector3());
  const size   = box.getSize(new Vector3()).length();
  const dist   = size * 1.8;                       // zoom-out factor

  const target = center.clone().add(new Vector3(dist, dist * 0.5, dist));
  // animate camera.position → target via @react-spring/three
}
```

Always animate via spring, never snap — sudden camera jumps disorient the
technician.

## Pattern 6 — Exploded view

```tsx
// ExplodedView.tsx
const explode = useSceneStore((s) => s.explodeAmount);   // 0..1

useFrame(() => {
  registry.forEach((part) => {
    const dir = part.originalPosition.clone().normalize();
    part.meshRef.position.lerpVectors(
      new Vector3(...part.originalPosition),
      new Vector3(...part.originalPosition).addScaledVector(dir, explode * 2),
      0.15,
    );
  });
});
```

For step-by-step disassembly, drive `explode` per `disassembly_group` so only
the parts in the current step move.

## Pattern 7 — Backend command consumer

```ts
// hooks/use3DCommands.ts
export function use3DCommands() {
  const queue    = useSceneStore((s) => s.commandQueue);
  const consume  = useSceneStore((s) => s.consumeCommand);
  const registry = useSceneStore((s) => s.partRegistry);

  useEffect(() => {
    const cmd = queue[0];
    if (!cmd) return;
    switch (cmd.method) {
      case "highlight_parts":  applyHighlight(cmd.params, registry); break;
      case "focus_part":       focusPart(cmd.params, registry);      break;
      case "explode_to_part":  explodeTo(cmd.params, registry);      break;
    }
    consume();
  }, [queue, registry, consume]);
}
```

## Don't

- Don't store `THREE.*` types in zustand selectors that hit React render —
  pass refs out of the store, not reactive Three objects.
- Don't traverse the scene every frame to find a part — always use the registry.
- Don't snap camera or part positions — always animate.
- Don't hardcode a vehicle path — always resolve via `manifest.json` from VIN.
- Don't put diagnostic logic here. The client renders; the backend reasons.

## References

- Blender side: `.claude/skills/blender-pipeline/SKILL.md`
- Bridge schema: `BRIDGE_CONTRACT.md`
- Shader formulas: CLAUDE.md §16
