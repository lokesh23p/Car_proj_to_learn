"use client";

import { useMemo } from "react";
import { Html } from "@react-three/drei";
import { Box3, Vector3 } from "three";

import { useSceneStore } from "@/store/sceneStore";

/**
 * PartTooltip — floats a small HTML overlay above the currently hovered part.
 *
 * Renders nothing when nothing is hovered. The anchor position is recomputed
 * on every render from the mesh world bbox top, which is cheap and avoids
 * having to mount/unmount on every hover change.
 */
export function PartTooltip() {
  const hoveredPartUid = useSceneStore((s) => s.hoveredPartUid);
  const partRegistry = useSceneStore((s) => s.partRegistry);

  const tooltip = useMemo(() => {
    if (!hoveredPartUid) return null;
    const part = partRegistry.get(hoveredPartUid);
    if (!part) return null;

    const box = new Box3().setFromObject(part.meshRef);
    const top = new Vector3(
      (box.min.x + box.max.x) / 2,
      box.max.y + 0.15,
      (box.min.z + box.max.z) / 2,
    );
    return { part, anchor: top };
  }, [hoveredPartUid, partRegistry]);

  if (!tooltip) return null;
  const { part, anchor } = tooltip;

  return (
    <Html
      position={[anchor.x, anchor.y, anchor.z]}
      center
      distanceFactor={6}
      zIndexRange={[100, 0]}
      pointerEvents="none"
    >
      <div
        style={{
          background: "rgba(15, 15, 18, 0.92)",
          color: "#f4f4f5",
          padding: "6px 10px",
          borderRadius: 6,
          fontFamily:
            "ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif",
          fontSize: 12,
          lineHeight: 1.35,
          minWidth: 160,
          border: "1px solid rgba(255,255,255,0.08)",
          boxShadow: "0 4px 18px rgba(0,0,0,0.4)",
          whiteSpace: "nowrap",
          userSelect: "none",
        }}
      >
        <div style={{ fontWeight: 600 }}>{part.displayName}</div>
        <div style={{ opacity: 0.7, fontSize: 11 }}>
          {part.system}
          {part.subsystem ? ` · ${part.subsystem}` : ""}
        </div>
        {part.partNumber && (
          <div style={{ opacity: 0.55, fontSize: 11, marginTop: 2 }}>
            P/N {part.partNumber}
          </div>
        )}
      </div>
    </Html>
  );
}
