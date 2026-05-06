"use client";

import { useMemo } from "react";
import { useSessionStore, type UxPhase } from "@/store/sessionStore";

const PHASE_LABELS: Array<{ phase: UxPhase; label: string }> = [
  { phase: "vehicle_connection", label: "Connected" },
  { phase: "active_scan", label: "Scan Active" },
  { phase: "scan_results", label: "Scan Complete" },
  { phase: "ai_analysis", label: "Analysis" },
  { phase: "diagnosis_review", label: "Diagnosis Review" },
  { phase: "repair_workflow", label: "Repair Active" },
  { phase: "session_completion", label: "Session Complete" },
];

export function PhaseBreadcrumb() {
  const uxPhase = useSessionStore((s) => s.uxPhase);

  const activeIdx = useMemo(() => {
    const idx = PHASE_LABELS.findIndex((item) => item.phase === uxPhase);
    return idx === -1 ? 0 : idx;
  }, [uxPhase]);

  return (
    <div className="pointer-events-none fixed left-4 top-[50px] z-30">
      <div className="pointer-events-auto rounded-sm border border-brand-border/60 bg-brand-black/75 px-3 py-1.5 backdrop-blur-sm">
        <p className="text-[10px] text-brand-muted">
          {PHASE_LABELS.map((item, idx) => (
            <span
              key={item.phase}
              className={idx <= activeIdx ? "text-brand-text" : "text-brand-muted/70"}
            >
              {idx > 0 && <span className="px-1 text-brand-muted/60">›</span>}
              {item.label}
            </span>
          ))}
        </p>
      </div>
    </div>
  );
}
