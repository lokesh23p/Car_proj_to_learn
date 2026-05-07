"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSessionStore, type RepairStep, type DiagnosisStatus } from "@/store/sessionStore";
import { useTelemetryStore } from "@/store/telemetryStore";
import { useSceneStore } from "@/store/sceneStore";
import { sendBridge } from "@/hooks/useBridge";
import { statusTokens, surfaceTokens } from "@/styles/tokens";
import { shouldBlockWorkflowNext } from "@/components/alerts/criticalAlertMetrics";

function hasMotion(step: RepairStep): boolean {
  return Array.isArray(step.motion) && step.motion.length > 0;
}

export function computeExplodeProgress(
  steps: RepairStep[],
  activeStep: number,
): number | null {
  if (activeStep < 1 || steps.length === 0) return null;
  let count = 0;
  for (const step of steps) {
    if (step.index > activeStep) break;
    if (step["3d_action"] === "explode" && hasMotion(step)) {
      count += 1;
    }
  }
  return count > 0 ? count : null;
}

// ─── sub-components ──────────────────────────────────────────────────

function ToolChip({ label }: { label: string }) {
  return (
    <span className="inline-flex max-w-[11rem] items-center gap-1 rounded border border-brand-border bg-brand-surface px-2 py-1 text-[10px] text-brand-muted">
      <svg className="h-3 w-3 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
        <path strokeLinecap="round" strokeLinejoin="round" d="M11.42 15.17 17.25 21A2.652 2.652 0 0 0 21 17.25l-5.877-5.877M11.42 15.17l-4.655 5.653a2.548 2.548 0 1 1-3.586-3.586l6.837-5.63M15.123 11.373a4.5 4.5 0 0 0 5.255-6.492l-3.275 3.276a3.004 3.004 0 0 1-2.25-2.25l3.276-3.276a4.5 4.5 0 0 0-6.491 5.255" />
      </svg>
      <span className="truncate">{label}</span>
    </span>
  );
}

function PartChip({ label }: { label: string }) {
  return (
    <span className="inline-flex max-w-[13rem] items-center gap-1 rounded border border-brand-accent/60 bg-[#001a1a] px-2 py-1 text-[10px] font-medium text-brand-accent">
      <svg className="h-3 w-3 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
        <path strokeLinecap="round" strokeLinejoin="round" d="m21 7.5-9-5.25L3 7.5m18 0-9 5.25m9-5.25v9l-9 5.25m0-9L3 7.5m9 5.25v9M3 7.5v9l9 5.25" />
      </svg>
      <span className="truncate">{label}</span>
    </span>
  );
}

function StepStateIcon({ state }: { state: "complete" | "active" | "upcoming" }) {
  if (state === "complete") {
    return (
      <span
        className="relative z-10 flex h-4 w-4 items-center justify-center rounded-full text-black"
        style={{ backgroundColor: statusTokens.ok }}
      >
        <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={3}>
          <path strokeLinecap="round" strokeLinejoin="round" d="m4.5 12.75 6 6 9-13.5" />
        </svg>
      </span>
    );
  }

  if (state === "active") {
    return (
      <span className="relative z-10 h-4 w-4 rounded-full bg-brand-accent shadow-[0_0_14px_rgba(6,182,212,0.7)] animate-pulse" />
    );
  }

  return (
    <span className="relative z-10 h-4 w-4 rounded-full border border-brand-muted/50 bg-brand-black" />
  );
}

function StepperItem({
  step,
  activeStep,
  isLastVisible,
}: {
  step: RepairStep;
  activeStep: number;
  isLastVisible: boolean;
}) {
  const isDone = step.index < activeStep;
  const isCurrent = step.index === activeStep;
  const isFailed = step.outcome === "fail" || step.blocked === true;
  const state = isDone ? "complete" : isCurrent ? "active" : "upcoming";

  return (
    <div
      className={[
        "relative grid min-h-9 grid-cols-[1rem_minmax(0,1fr)] gap-2 rounded-md border px-2 py-1.5 transition-colors",
        isCurrent
          ? "border-[#3B82F6]/75 bg-[#0B1E3D] shadow-[0_0_0_1px_rgba(59,130,246,0.3)]"
          : isDone
            ? "border-[#22C55E]/45 bg-[#052E17]/60"
            : "border-brand-border/40 bg-brand-black/20",
      ].join(" ")}
      title={step.outcome_details ?? step.replan_reason ?? step.instruction}
    >
      {!isLastVisible && (
        <span className="absolute left-[15px] top-6 bottom-[-10px] w-px bg-brand-border/70" />
      )}
      <div className="pt-0.5">
        <StepStateIcon state={state} />
      </div>
      <div className="min-w-0">
        <span className="block text-[9px] leading-none text-brand-muted">Step {step.index}</span>
        <span
          className={[
            "block truncate text-[11px] leading-snug",
            isFailed ? "font-semibold text-brand-warning" : "",
            !isFailed && isCurrent ? "font-semibold text-[#DBEAFE]" : "",
            !isFailed && isDone ? "text-[#86EFAC]" : "",
            !isFailed && !isDone && !isCurrent ? "text-brand-muted" : "",
          ].join(" ")}
        >
          {step.instruction}
        </span>
      </div>
    </div>
  );
}

function WarningStack({
  warnings,
  showAll,
  onToggle,
}: {
  warnings: string[];
  showAll: boolean;
  onToggle: () => void;
}) {
  if (warnings.length === 0) return null;
  const visible = showAll ? warnings : warnings.slice(0, 1);

  return (
    <div className="space-y-1.5">
      {visible.map((warning, index) => (
        <WarningCallout key={`${index}-${warning}`} text={warning} />
      ))}
      {warnings.length > 1 && (
        <button
          type="button"
          onClick={onToggle}
          className="text-[10px] font-medium text-brand-warning transition-colors hover:text-brand-warning/80"
        >
          {showAll ? "Hide warnings" : `Show all warnings (${warnings.length})`}
        </button>
      )}
    </div>
  );
}

function TorqueSpec({ nm }: { nm: number }) {
  return (
    <div className="flex items-center gap-2 rounded-lg border border-brand-gold/50 bg-[#020E12] px-3 py-2">
      <svg className="h-4 w-4 shrink-0 text-brand-gold" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
        <path strokeLinecap="round" strokeLinejoin="round" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
        <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
      </svg>
      <span className="font-mono text-xs font-semibold text-brand-gold">Torque: {nm} Nm</span>
    </div>
  );
}

function WarningCallout({ text }: { text: string }) {
  return (
    <div className="flex items-start gap-2 rounded-lg border border-brand-warning/50 bg-[#031014] px-3 py-2">
      <svg className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand-warning" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
        <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
      </svg>
      <p className="text-[11px] leading-tight text-brand-warning">{text}</p>
    </div>
  );
}

/** Modal overlay for skip / problem feedback. */
function FeedbackModal({
  title,
  placeholder,
  onConfirm,
  onCancel,
}: {
  title: string;
  placeholder: string;
  onConfirm: (text: string) => void | Promise<void>;
  onCancel: () => void;
}) {
  const [text, setText] = useState("");

  return (
    <div className="pointer-events-auto fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div
        className="w-80 rounded-xl border p-5 shadow-2xl"
        style={{
          backgroundColor: surfaceTokens.overlay,
          borderColor: surfaceTokens.floating,
        }}
      >
        <h3 className="mb-3 text-sm font-semibold text-brand-text">{title}</h3>
        <textarea
          autoFocus
          className="w-full resize-none rounded-lg border border-brand-border bg-brand-black px-3 py-2 text-xs text-brand-text placeholder-brand-muted focus:outline-none focus:border-brand-accent/60 focus:ring-1 focus:ring-brand-accent/40"
          rows={3}
          placeholder={placeholder}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="mt-4 flex justify-end gap-2">
          <button
            onClick={onCancel}
            className="rounded-lg px-3 py-1.5 text-xs text-brand-muted transition-colors hover:text-brand-text"
          >
            Cancel
          </button>
          <button
            onClick={() => void onConfirm(text.trim())}
            className="rounded-lg bg-brand-accent px-3 py-1.5 text-xs font-semibold text-black transition-colors hover:bg-brand-accent/90"
          >
            Confirm
          </button>
        </div>
      </div>
    </div>
  );
}

/** Thumbs up/down row shown at workflow completion. */
function RepairFeedbackRow({
  diagnosisId,
  onVoted,
}: {
  diagnosisId: string;
  onVoted: () => void;
}) {
  const [voted, setVoted] = useState<"up" | "down" | null>(null);
  const sessionId = useSessionStore((s) => s.sessionId);
  const updateDiagnosisStatus = useSessionStore((s) => s.updateDiagnosisStatus);

  const vote = (success: boolean) => {
    if (voted) return;
    const rating = success ? 5 : 2;
    const nextStatus: DiagnosisStatus = success ? "resolved" : "rejected";
    setVoted(success ? "up" : "down");
    sendBridge("feedback", {
      diagnosis_id: diagnosisId,
      rating,
      session_id: sessionId,
    }).catch(() => {});
    updateDiagnosisStatus(diagnosisId, nextStatus);
    onVoted();
  };

  if (voted) {
    return (
      <p className="mt-2 text-center text-[11px] text-brand-lime/70">
        {voted === "up" ? "Logged as success." : "Logged. We'll review this diagnosis."}
      </p>
    );
  }

  return (
    <div className="mt-3 flex flex-col items-center gap-2 border-t border-brand-lime/30 pt-3">
      <p className="text-xs text-brand-lime">Was this repair successful?</p>
      <div className="flex gap-3">
        <button
          onClick={() => vote(true)}
          className="rounded-lg bg-brand-lime/20 px-3 py-1.5 text-xs font-medium text-brand-lime transition-colors hover:bg-brand-lime/30"
        >
          Yes ✓
        </button>
        <button
          onClick={() => vote(false)}
          className="rounded-lg border border-brand-border px-3 py-1.5 text-xs text-brand-muted transition-colors hover:bg-brand-surface"
        >
          No ✗
        </button>
      </div>
    </div>
  );
}

/** Success toast shown once workflow completes. Auto-dismisses after feedback or timeout. */
function CompletionToast({
  onDismiss,
  diagnosisId,
}: {
  onDismiss: () => void;
  diagnosisId?: string;
}) {
  const [feedbackSent, setFeedbackSent] = useState(false);

  // Auto-dismiss quickly so UI returns to Diagnoses automatically.
  useEffect(() => {
    const delay = feedbackSent ? 1200 : 2500;
    const t = setTimeout(onDismiss, delay);
    return () => clearTimeout(t);
  }, [onDismiss, feedbackSent]);

  return (
    <div className="pointer-events-auto mx-auto w-full max-w-xl p-3">
      <div className="flex flex-col rounded-xl border border-brand-lime/50 bg-brand-black/95 px-5 py-3 shadow-2xl backdrop-blur-sm">
        <div className="flex items-center gap-3">
          <svg className="h-5 w-5 text-brand-lime" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <div>
            <p className="text-sm font-semibold text-brand-lime">Repair complete!</p>
            <p className="text-[11px] text-brand-lime/70">All steps finished. 3D view restored.</p>
          </div>
          <button onClick={onDismiss} className="ml-2 text-brand-muted hover:text-brand-lime">
            <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>
        {diagnosisId && !feedbackSent && (
          <RepairFeedbackRow
            diagnosisId={diagnosisId}
            onVoted={() => setFeedbackSent(true)}
          />
        )}
      </div>
    </div>
  );
}

// ─── main panel ──────────────────────────────────────────────────────

export function WorkflowPanel() {
  const steps         = useSessionStore((s) => s.repairSteps);
  const activeStep    = useSessionStore((s) => s.activeRepairStep);
  const isActive      = useSessionStore((s) => s.isWorkflowActive);
  const sequenceId    = useSessionStore((s) => s.workflowSequenceId);
  const sessionId     = useSessionStore((s) => s.sessionId);
  const primaryDiagnosisId = useSessionStore(
    (s) => s.workflowDiagnosisId ?? s.diagnoses[0]?.id,
  );
  const currentDiagnosis = useSessionStore(
    (s) => s.diagnoses.find((d) => d.id === (s.workflowDiagnosisId ?? s.diagnoses[0]?.id)),
  );
  const primaryDtcCode = currentDiagnosis?.evidence?.[0]?.match(/^([A-Z]\d{4})/)?.[1] ?? null;
  const advanceStep   = useSessionStore((s) => s.advanceStep);
  const retreatStep   = useSessionStore((s) => s.retreatStep);
  const updateOutcome = useSessionStore((s) => s.updateStepOutcome);
  const clearWorkflow = useSessionStore((s) => s.clearWorkflow);
  const updateDiagnosisStatus = useSessionStore((s) => s.updateDiagnosisStatus);
  const setExplodedStep  = useSceneStore((s) => s.setExplodedStep);
  const highlightParts   = useSceneStore((s) => s.highlightParts);
  const focusPart        = useSceneStore((s) => s.focusPart);
  const clearHighlights  = useSceneStore((s) => s.clearHighlights);
  const resetExplode     = useSceneStore((s) => s.resetExplode);
  const resetCamera      = useSceneStore((s) => s.resetCamera);
  const animSettled      = useSceneStore((s) => s.animationSettled);
  const criticalAlerts   = useTelemetryStore((s) => s.criticalAlerts);

  const [skipModalOpen,    setSkipModalOpen]    = useState(false);
  const [problemModalOpen, setProblemModalOpen] = useState(false);
  const problemLoading    = useSessionStore((s) => s.awaitingReplan);
  const setAwaitingReplan = useSessionStore((s) => s.setAwaitingReplan);
  const [showCompletion,   setShowCompletion]   = useState(false);
  const [showFullInstruction, setShowFullInstruction] = useState(false);
  const [showAllWarnings, setShowAllWarnings] = useState(false);
  const stepListRef = useRef<HTMLDivElement | null>(null);
  const prevActiveStepRef = useRef(0);

  // Current step data (null between steps or when inactive)
  const currentStep: RepairStep | undefined = steps.find((s) => s.index === activeStep);
  const isLastStep = activeStep === steps.length;
  const explodeProgress = computeExplodeProgress(steps, activeStep);
  const blockedByCriticalAlert = shouldBlockWorkflowNext(isActive, criticalAlerts);

  useEffect(() => {
    setShowFullInstruction(false);
    setShowAllWarnings(false);
  }, [activeStep]);

  useEffect(() => {
    const listEl = stepListRef.current;
    if (!listEl) return;
    const activeEl = listEl.querySelector<HTMLElement>(`[data-step-index="${activeStep}"]`);
    if (!activeEl) return;
    const movedForward = activeStep > prevActiveStepRef.current;
    activeEl.scrollIntoView({
      behavior: "smooth",
      block: movedForward ? "center" : "nearest",
    });
    prevActiveStepRef.current = activeStep;
  }, [activeStep, steps.length]);

  // ── 3D orchestration when step changes ──────────────────────
  useEffect(() => {
    // While completion toast is visible we intentionally keep the model reset
    // (non-exploded, no highlights) instead of re-applying last-step visuals.
    if (!isActive || !currentStep || showCompletion) return;

    // Only advance disassembly on explode-eligible steps.
    setExplodedStep(explodeProgress, sequenceId ?? undefined);

    // Keep highlights step-scoped: clear previous step highlights first.
    clearHighlights();

    // Highlight + focus part for this step in 3D.
    if (currentStep.part_uids.length > 0) {
      highlightParts(currentStep.part_uids, "warning");
      focusPart(currentStep.part_uids[0]);
    }
  }, [
    isActive, activeStep, currentStep, sequenceId, showCompletion, explodeProgress,
    setExplodedStep, clearHighlights, highlightParts, focusPart,
  ]);

  // ── cleanup when panel closes ────────────────────────────────
  const cleanupScene = useCallback(() => {
    resetExplode();
    clearHighlights();
    resetCamera();
  }, [resetExplode, clearHighlights, resetCamera]);

  const handleComplete = useCallback(() => {
    // Signal Home layout to bring technician back to diagnosis context automatically.
    window.dispatchEvent(new CustomEvent("autodiag:repair-complete"));
    cleanupScene();
    setShowCompletion(true);

    if (primaryDiagnosisId) {
      // Mark diagnosis completed immediately so revisits do not reopen as active repair.
      updateDiagnosisStatus(primaryDiagnosisId, "resolved");
      const outcomes = steps.map((s) => s.outcome ?? "pass");
      const overall = outcomes.includes("fail") ? "failed"
                    : outcomes.includes("skip") ? "partial"
                    : "success";
      sendBridge("repair_completed", {
        session_id: sessionId,
        diagnosis_id: primaryDiagnosisId,
        outcome: overall,
        step_outcomes: steps.map((s) => ({ index: s.index, outcome: s.outcome ?? "pass" })),
      }).catch((e) => console.warn("[workflow] repair_completed send failed:", e));
    }
    // Clear workflow immediately so right-side workflow rail does not persist.
    clearWorkflow();
  }, [cleanupScene, clearWorkflow, primaryDiagnosisId, sessionId, steps, updateDiagnosisStatus]);

  const handleDismiss = useCallback(() => {
    cleanupScene();
    clearWorkflow();
  }, [cleanupScene, clearWorkflow]);

  // ── step controls ────────────────────────────────────────────

  const handleNext = useCallback(() => {
    if (blockedByCriticalAlert) return;
    if (!currentStep) return;
    updateOutcome(currentStep.index, "pass");
    sendBridge("step_outcome", {
      step_index: currentStep.index,
      outcome: "pass",
      session_id: sessionId,
    }).catch((e) => console.warn("[workflow] step_outcome send failed:", e));

    if (isLastStep) {
      handleComplete();
    } else {
      advanceStep();
    }
  }, [
    currentStep,
    blockedByCriticalAlert,
    isLastStep,
    sessionId,
    updateOutcome,
    advanceStep,
    handleComplete,
  ]);

  const handleBack = useCallback(() => {
    retreatStep();
  }, [retreatStep]);

  const handleSkipConfirm = useCallback(
    (reason: string) => {
      if (!currentStep) return;
      setSkipModalOpen(false);
      updateOutcome(currentStep.index, "skip");
      sendBridge("step_outcome", {
        step_index: currentStep.index,
        outcome: "skip",
        reason: reason || "no reason given",
        session_id: sessionId,
      }).catch((e) => console.warn("[workflow] step_outcome skip send failed:", e));

      if (isLastStep) {
        handleComplete();
      } else {
        advanceStep();
      }
    },
    [
      currentStep,
      isLastStep,
      sessionId,
      updateOutcome,
      advanceStep,
      handleComplete,
    ],
  );

  const handleProblemConfirm = useCallback(
    (details: string) => {
      if (!currentStep) return;
      setProblemModalOpen(false);
      setAwaitingReplan(true);
      updateOutcome(currentStep.index, "fail");
      sendBridge("step_outcome", {
        step_index: currentStep.index,
        outcome: "fail",
        details: details || "no details provided",
        session_id: sessionId,
      }).catch((e) => console.warn("[workflow] step_outcome fail send failed:", e));
      // Loader stays on until the backend's start_workflow message arrives and
      // setWorkflow() clears awaitingReplan in the store.
    },
    [currentStep, sessionId, updateOutcome, setAwaitingReplan],
  );

  // ── render guard ─────────────────────────────────────────────
  if (!isActive && !showCompletion) return null;

  if (showCompletion) {
    return (
      <CompletionToast
        diagnosisId={primaryDiagnosisId}
        onDismiss={() => {
          cleanupScene();
          setShowCompletion(false);
          clearWorkflow();
        }}
      />
    );
  }

  const remainingMin = steps
    .filter((s) => s.index >= activeStep)
    .reduce((acc, s) => acc + (s.estimated_minutes ?? 0), 0);
  const currentWarnings = currentStep
    ? [
        currentStep.replanned_from_step != null
          ? `Replanned after step ${currentStep.replanned_from_step}: ${currentStep.replan_reason?.replaceAll("_", " ") ?? "technician problem"}`
          : null,
        currentStep.blocked
          ? `Blocked: ${currentStep.outcome_details ?? currentStep.replan_reason ?? "technician reported a problem"}`
          : null,
        currentStep.warning,
      ].filter((warning): warning is string => Boolean(warning))
    : [];

  return (
    <>
      {/* Modals */}
      {skipModalOpen && (
        <FeedbackModal
          title="Skip step — why?"
          placeholder="e.g. already done, not applicable…"
          onConfirm={handleSkipConfirm}
          onCancel={() => setSkipModalOpen(false)}
        />
      )}
      {problemModalOpen && (
        <FeedbackModal
          title="Describe the problem"
          placeholder="e.g. bolt stripped, part damaged…"
          onConfirm={handleProblemConfirm}
          onCancel={() => setProblemModalOpen(false)}
        />
      )}

      {/* Panel */}
      <div
        className="pointer-events-auto flex h-full w-full flex-col overflow-hidden rounded-t-xl border-t shadow-2xl backdrop-blur-md"
        style={{
          backgroundColor: surfaceTokens.raised,
          borderColor: surfaceTokens.elevated,
          backgroundImage:
            "linear-gradient(180deg, rgba(5,18,24,0.88) 0%, rgba(2,10,13,0.95) 100%), radial-gradient(circle at 8% -20%, rgba(128,242,255,0.08), transparent 44%)",
          boxShadow:
            "inset 0 1px 0 rgba(128,242,255,0.12), 0 16px 32px rgba(0,0,0,0.5), 0 0 22px rgba(0,229,255,0.08)",
        }}
      >

        {/* ── header ── */}
        <div
          className="flex shrink-0 items-center justify-between gap-3 border-b px-4 py-2"
          style={{ borderColor: surfaceTokens.elevated }}
        >
          <div className="flex min-w-0 items-center gap-2">
            <svg className="h-4 w-4 shrink-0 text-brand-accent" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M11.42 15.17L17.25 21A2.652 2.652 0 0021 17.25l-5.877-5.877M11.42 15.17l2.496-3.03c.317-.384.74-.626 1.208-.766M11.42 15.17l-4.655 5.653a2.548 2.548 0 11-3.586-3.586l6.837-5.63m5.108-.233c.55-.164 1.163-.188 1.743-.14a4.5 4.5 0 004.486-6.336l-3.276 3.277a3.004 3.004 0 01-2.25-2.25l3.276-3.276a4.5 4.5 0 00-6.336 4.486c.091 1.076-.071 2.264-.904 2.95l-.102.085m-1.745 1.437L5.909 7.5H4.5L2.25 3.75l1.5-1.5L7.5 4.5v1.409l4.26 4.26m-1.745 1.437l1.745-1.437m6.615 8.206L15.75 15.75M4.867 19.125h.008v.008h-.008v-.008z" />
            </svg>
            <div className="flex min-w-0 items-baseline gap-2">
              <span className="ui-title shrink-0 text-xs font-semibold text-brand-text">
                Repair Workflow — Step {activeStep} / {steps.length}
              </span>
              {currentDiagnosis && (
                <span className="flex min-w-0 items-center gap-1 truncate text-[10px] text-brand-muted">
                  {primaryDtcCode && (
                    <span className="font-mono text-brand-accent">{primaryDtcCode}</span>
                  )}
                  <span className="truncate">{currentDiagnosis.summary}</span>
                </span>
              )}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-3">
            <span className="text-[10px] text-brand-muted">{remainingMin} min remaining</span>
            <button
              onClick={handleDismiss}
              className="btn-enterprise flex h-7 w-7 items-center justify-center text-brand-muted transition-colors hover:text-brand-text"
              title="Dismiss workflow"
            >
              <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>
        </div>

        {/* ── body: step list + current step card ── */}
        <div className="flex min-h-0 flex-1 overflow-hidden">

          {/* Stepper (left column) */}
          <div
            className="flex w-[clamp(160px,15%,200px)] shrink-0 flex-col overflow-hidden border-r px-2 py-2"
            style={{
              backgroundColor: surfaceTokens.base,
              borderColor: surfaceTokens.elevated,
              backgroundImage:
                "linear-gradient(180deg, rgba(2,12,16,0.95) 0%, rgba(1,8,11,0.98) 100%)",
            }}
          >
            <div className="px-1 pb-1">
              <p className="text-[10px] font-semibold tracking-[0.12em] text-brand-muted">WORKFLOW STEPS</p>
            </div>
            <div ref={stepListRef} className="min-h-0 flex-1 space-y-1 overflow-y-auto pr-1">
              {steps.map((step, index) =>
                problemLoading && step.index > activeStep ? (
                  <div key={step.index} className="h-7 animate-pulse rounded bg-brand-border/20" />
                ) : (
                  <StepperItem
                    key={step.index}
                    step={step}
                    activeStep={activeStep}
                    isLastVisible={index === steps.length - 1}
                  />
                )
              )}
            </div>
          </div>

          {/* Current step detail (right column) */}
          {currentStep ? (
            <div
              className="relative flex min-w-0 flex-1 flex-col overflow-hidden"
              style={{
                backgroundColor: surfaceTokens.raised,
                backgroundImage:
                  "linear-gradient(180deg, rgba(4,18,24,0.75) 0%, rgba(2,10,13,0.95) 100%)",
              }}
            >
              {problemLoading && (
                <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 bg-[rgba(2,10,13,0.80)] backdrop-blur-sm">
                  <svg className="h-5 w-5 animate-spin text-brand-warning" fill="none" viewBox="0 0 24 24">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4l3-3-3-3v4a8 8 0 00-8 8h4z" />
                  </svg>
                  <p className="text-xs font-semibold text-brand-warning">Replanning workflow…</p>
                  <p className="text-[10px] text-brand-muted">Recalculating the repair path</p>
                </div>
              )}
              <div className="min-h-0 flex-1 space-y-2 overflow-hidden px-4 py-3">
                {/* Instruction */}
                <div>
                  <p
                    className={[
                      "text-[15px] font-medium leading-snug text-brand-text",
                      showFullInstruction ? "" : "line-clamp-3",
                    ].join(" ")}
                  >
                    {currentStep.instruction}
                  </p>
                  <button
                    type="button"
                    onClick={() => setShowFullInstruction((value) => !value)}
                    className="mt-1 text-[10px] font-medium text-brand-accent transition-colors hover:text-brand-accent/80"
                  >
                    {showFullInstruction ? "Show less" : "Show more"}
                  </button>
                </div>

                {/* Alerts */}
                <WarningStack
                  warnings={currentWarnings}
                  showAll={showAllWarnings}
                  onToggle={() => setShowAllWarnings((value) => !value)}
                />

                {/* Tools + parts */}
                <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                  {currentStep.tools.map((t) => (
                    <ToolChip key={t} label={t} />
                  ))}
                  {currentStep.part_uids.map((partUid) => (
                    <PartChip key={partUid} label={partUid} />
                  ))}
                </div>

                <div className="flex items-center gap-2">
                  {currentStep.torque_nm != null && (
                    <TorqueSpec nm={currentStep.torque_nm} />
                  )}
                  {currentStep.estimated_minutes > 0 && (
                    <span className="ml-auto text-right text-[10px] text-brand-muted">
                      ~{currentStep.estimated_minutes} min
                    </span>
                  )}
                </div>
              </div>

              {/* Controls */}
              <div
                className="grid shrink-0 grid-cols-[1fr_auto_1fr] items-center gap-3 border-t px-4 py-2"
                style={{ borderColor: surfaceTokens.elevated }}
              >
                <div className="flex justify-start">
                  <button
                    onClick={handleBack}
                    disabled={activeStep <= 1 || problemLoading}
                    className="btn-enterprise px-2.5 py-1.5 text-xs disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    ← Back
                  </button>
                </div>
                <div className="flex items-center justify-center gap-2">
                  <button
                    onClick={() => setSkipModalOpen(true)}
                    disabled={problemLoading}
                    className="btn-enterprise px-2.5 py-1.5 text-xs disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    Skip
                  </button>
                  <span className="h-4 w-px bg-brand-border" />
                  <button
                    onClick={() => setProblemModalOpen(true)}
                    disabled={problemLoading}
                    className="btn-enterprise border-brand-warning/50 px-2.5 py-1.5 text-xs text-brand-warning hover:border-brand-warning/80 hover:bg-[#031014] disabled:opacity-40 disabled:cursor-not-allowed"
                  >
                    {problemLoading ? "Replanning…" : "Problem"}
                  </button>
                </div>
                <div className="flex justify-end">
                  <button
                    onClick={handleNext}
                    disabled={!animSettled || blockedByCriticalAlert || problemLoading}
                    className="btn-primary flex items-center gap-1.5 px-4 py-1.5 text-xs font-semibold disabled:opacity-50 disabled:cursor-not-allowed"
                    title={
                      problemLoading
                        ? "Waiting for replanned steps…"
                        : blockedByCriticalAlert
                          ? "Resolve critical sensor alert before continuing"
                          : animSettled
                            ? undefined
                            : "Waiting for 3D animation…"
                    }
                  >
                    {isLastStep ? "Complete ✓" : "Next Step →"}
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div className="flex flex-1 items-center justify-center text-xs text-brand-muted">
              No step selected
            </div>
          )}
        </div>
      </div>
    </>
  );
}
