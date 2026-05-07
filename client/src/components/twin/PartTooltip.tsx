"use client";

import { useEffect, useRef, useState, useMemo } from "react";
import { Html } from "@react-three/drei";
import { Box3, Vector3 } from "three";

import { useSceneStore, SEVERITY_COLORS, type HighlightSeverity } from "@/store/sceneStore";
import { useSessionStore } from "@/store/sessionStore";

const HOVER_DELAY_MS = 150;

const SEVERITY_LABELS: Record<HighlightSeverity, string> = {
  info: "Info",
  high: "High",
  warning: "Warning",
  critical: "Critical",
};

/**
 * PartTooltip — floats a small HTML overlay above the currently hovered part.
 *
 * Appearance is delayed by HOVER_DELAY_MS to prevent flicker when the pointer
 * sweeps across parts. Shows the part name and, when applicable, a diagnostic
 * state badge derived from active highlights and session diagnoses.
 */
export function PartTooltip() {
  const hoveredPartUid = useSceneStore((s) => s.hoveredPartUid);
  const partRegistry = useSceneStore((s) => s.partRegistry);
  const highlights = useSceneStore((s) => s.highlights);
  const diagnoses = useSessionStore((s) => s.diagnoses);

  // Delayed UID — tooltip only becomes visible after HOVER_DELAY_MS.
  const [visibleUid, setVisibleUid] = useState<string | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (timerRef.current) clearTimeout(timerRef.current);
    if (!hoveredPartUid) {
      setVisibleUid(null);
      return;
    }
    timerRef.current = setTimeout(() => setVisibleUid(hoveredPartUid), HOVER_DELAY_MS);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [hoveredPartUid]);

  const tooltip = useMemo(() => {
    if (!visibleUid) return null;
    const part = partRegistry.get(visibleUid);
    if (!part) return null;

    const box = new Box3().setFromObject(part.meshRef);
    const anchor = new Vector3(
      (box.min.x + box.max.x) / 2,
      box.max.y + 0.15,
      (box.min.z + box.max.z) / 2,
    );

    // Diagnostic badge: Root Cause > highlight severity > Suspect
    const highlight = highlights.get(visibleUid);
    const activeDiagnoses = diagnoses.filter(
      (d) => !d.status || d.status === "active" || d.status === "in_repair",
    );
    const isRootCause = activeDiagnoses.some((d) => d.rootCausePartUid === visibleUid);
    const isSuspect =
      !isRootCause &&
      activeDiagnoses.some((d) => d.affectedPartUids?.includes(visibleUid));

    let badge: { label: string; color: string } | null = null;
    if (isRootCause) {
      badge = { label: "Root Cause", color: SEVERITY_COLORS.critical };
    } else if (highlight) {
      badge = {
        label: SEVERITY_LABELS[highlight.severity],
        color: SEVERITY_COLORS[highlight.severity],
      };
    } else if (isSuspect) {
      badge = { label: "Suspect", color: SEVERITY_COLORS.warning };
    }

    return { part, anchor, badge };
  }, [visibleUid, partRegistry, highlights, diagnoses]);

  if (!tooltip) return null;
  const { part, anchor, badge } = tooltip;

  return (
    <Html
      position={[anchor.x, anchor.y, anchor.z]}
      center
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
          minWidth: 120,
          border: "1px solid rgba(255,255,255,0.08)",
          boxShadow: "0 4px 18px rgba(0,0,0,0.4)",
          whiteSpace: "nowrap",
          userSelect: "none",
        }}
      >
        <div style={{ fontWeight: 600 }}>{part.displayName}</div>
        {badge && (
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 4,
              marginTop: 4,
              padding: "1px 6px",
              borderRadius: 4,
              fontSize: 10,
              fontWeight: 600,
              letterSpacing: "0.04em",
              background: `${badge.color}22`,
              color: badge.color,
              border: `1px solid ${badge.color}55`,
            }}
          >
            <span
              style={{
                width: 5,
                height: 5,
                borderRadius: "50%",
                background: badge.color,
                display: "inline-block",
                flexShrink: 0,
              }}
            />
            {badge.label}
          </div>
        )}
      </div>
    </Html>
  );
}
