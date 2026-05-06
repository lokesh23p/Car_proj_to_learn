"use client";

import { useSessionStore } from "@/store/sessionStore";
import { useSceneStore } from "@/store/sceneStore";
import { surfaceTokens } from "@/styles/tokens";

/**
 * Phase 7: no automatic fly-to when multiple faults are active — technician selects a part (X-Ray),
 * then explicitly zooms or steps into exploded view.
 */
export function DiagnosisInspectToolbar() {
  const uxPhase = useSessionStore((s) => s.uxPhase);
  const selectedPartUid = useSceneStore((s) => s.selectedPartUid);
  const focusPart = useSceneStore((s) => s.focusPart);
  const nextExplodeStep = useSceneStore((s) => s.nextExplodeStep);
  const resetExplode = useSceneStore((s) => s.resetExplode);

  if (uxPhase !== "diagnosis_review" || !selectedPartUid) return null;

  return (
    <div
      className="flex items-center gap-2 rounded-sm border px-2 py-1.5 shadow-lg backdrop-blur-sm"
      style={{
        backgroundColor: `${surfaceTokens.overlay}E6`,
        borderColor: surfaceTokens.elevated,
      }}
    >
      <span className="ui-label max-w-[10rem] truncate text-[9px] text-brand-muted">
        Part selected
      </span>
      <button
        type="button"
        onClick={() => focusPart(selectedPartUid, 1.25, true)}
        className="btn-primary px-2.5 py-1 text-[10px] font-semibold"
      >
        Focus camera
      </button>
      <button
        type="button"
        onClick={() => nextExplodeStep()}
        className="btn-enterprise px-2.5 py-1 text-[10px] font-medium"
      >
        Explode view
      </button>
      <button
        type="button"
        onClick={() => resetExplode()}
        className="btn-enterprise px-2 py-1 text-[10px]"
        title="Reset exploded view"
      >
        Reset
      </button>
    </div>
  );
}
