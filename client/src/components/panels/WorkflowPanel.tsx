"use client";

import { useCallback, useEffect, useState } from "react";
import { useSessionStore, type RepairStep, type DiagnosisStatus } from "@/store/sessionStore";
import { useSceneStore } from "@/store/sceneStore";
import { sendBridge } from "@/hooks/useBridge";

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
    <span className="inline-block rounded border border-neutral-600 bg-neutral-800 px-1.5 py-0.5 text-[10px] text-neutral-300">
      {label}
    </span>
  );
}

function TorqueSpec({ nm }: { nm: number }) {
  return (
    <div className="flex items-center gap-2 rounded-lg border border-amber-700/50 bg-amber-950/50 px-3 py-2">
      <svg className="h-4 w-4 shrink-0 text-amber-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
        <path strokeLinecap="round" strokeLinejoin="round" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
        <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
      </svg>
      <span className="text-xs font-semibold text-amber-300">Torque: {nm} Nm</span>
    </div>
  );
}

function WarningCallout({ text }: { text: string }) {
  return (
    <div className="flex items-start gap-2 rounded-lg border border-red-700/50 bg-red-950/50 px-3 py-2">
      <svg className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
        <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
      </svg>
      <p className="text-[11px] leading-tight text-red-300">{text}</p>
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
  onConfirm: (text: string) => void;
  onCancel: () => void;
}) {
  const [text, setText] = useState("");

  return (
    <div className="pointer-events-auto fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="w-80 rounded-xl border border-neutral-700 bg-neutral-900 p-5 shadow-2xl">
        <h3 className="mb-3 text-sm font-semibold text-neutral-200">{title}</h3>
        <textarea
          autoFocus
          className="w-full resize-none rounded-lg border border-neutral-700 bg-neutral-800 px-3 py-2 text-xs text-neutral-200 placeholder-neutral-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
          rows={3}
          placeholder={placeholder}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="mt-4 flex justify-end gap-2">
          <button
            onClick={onCancel}
            className="rounded-lg px-3 py-1.5 text-xs text-neutral-400 transition-colors hover:text-neutral-200"
          >
            Cancel
          </button>
          <button
            onClick={() => onConfirm(text.trim())}
            className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500"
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
      <p className="mt-2 text-center text-[11px] text-emerald-400/70">
        {voted === "up" ? "Logged as success." : "Logged. We'll review this diagnosis."}
      </p>
    );
  }

  return (
    <div className="mt-3 flex flex-col items-center gap-2 border-t border-emerald-800/40 pt-3">
      <p className="text-xs text-emerald-300">Was this repair successful?</p>
      <div className="flex gap-3">
        <button
          onClick={() => vote(true)}
          className="rounded-lg bg-emerald-700/50 px-3 py-1.5 text-xs font-medium text-emerald-200 transition-colors hover:bg-emerald-600/60"
        >
          Yes ✓
        </button>
        <button
          onClick={() => vote(false)}
          className="rounded-lg border border-neutral-600 px-3 py-1.5 text-xs text-neutral-400 transition-colors hover:bg-neutral-800"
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

  // Auto-dismiss: wait 8s if no feedback yet, 3s after feedback sent
  useEffect(() => {
    const delay = feedbackSent ? 3000 : 8000;
    const t = setTimeout(onDismiss, delay);
    return () => clearTimeout(t);
  }, [onDismiss, feedbackSent]);

  return (
    <div className="pointer-events-auto fixed bottom-4 left-1/2 z-50 -translate-x-1/2">
      <div className="flex flex-col rounded-xl border border-emerald-700/50 bg-emerald-950/90 px-5 py-3 shadow-2xl backdrop-blur-sm">
        <div className="flex items-center gap-3">
          <svg className="h-5 w-5 text-emerald-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <div>
            <p className="text-sm font-semibold text-emerald-300">Repair complete!</p>
            <p className="text-[11px] text-emerald-400/70">All steps finished. 3D view restored.</p>
          </div>
          <button onClick={onDismiss} className="ml-2 text-emerald-600 hover:text-emerald-400">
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
  const setExplodedStep  = useSceneStore((s) => s.setExplodedStep);
  const highlightParts   = useSceneStore((s) => s.highlightParts);
  const focusPart        = useSceneStore((s) => s.focusPart);
  const clearHighlights  = useSceneStore((s) => s.clearHighlights);
  const resetExplode     = useSceneStore((s) => s.resetExplode);
  const animSettled      = useSceneStore((s) => s.animationSettled);

  const [skipModalOpen,    setSkipModalOpen]    = useState(false);
  const [problemModalOpen, setProblemModalOpen] = useState(false);
  const [showCompletion,   setShowCompletion]   = useState(false);

  // Current step data (null between steps or when inactive)
  const currentStep: RepairStep | undefined = steps.find((s) => s.index === activeStep);
  const isLastStep = activeStep === steps.length;
  const explodeProgress = computeExplodeProgress(steps, activeStep);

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
  }, [resetExplode, clearHighlights]);

  const handleComplete = useCallback(() => {
    cleanupScene();
    setShowCompletion(true);

    if (primaryDiagnosisId) {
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
  }, [cleanupScene, primaryDiagnosisId, sessionId, steps]);

  const handleDismiss = useCallback(() => {
    cleanupScene();
    clearWorkflow();
  }, [cleanupScene, clearWorkflow]);

  // ── step controls ────────────────────────────────────────────

  const handleNext = useCallback(() => {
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
      updateOutcome(currentStep.index, "fail");
      sendBridge("step_outcome", {
        step_index: currentStep.index,
        outcome: "fail",
        details: details || "no details provided",
        session_id: sessionId,
      }).catch((e) => console.warn("[workflow] step_outcome fail send failed:", e));
      // Don't advance — let technician review or the AI reassess.
    },
    [currentStep, sessionId, updateOutcome],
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

  const progressPct = steps.length > 0 ? ((activeStep - 1) / steps.length) * 100 : 0;
  const remainingMin = steps
    .filter((s) => s.index >= activeStep)
    .reduce((acc, s) => acc + (s.estimated_minutes ?? 0), 0);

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
      <div className="pointer-events-auto flex max-h-72 w-full flex-col overflow-hidden rounded-t-xl border-t border-neutral-700/80 bg-neutral-950/95 shadow-2xl backdrop-blur-md">

        {/* ── header ── */}
        <div className="flex items-center justify-between border-b border-neutral-800 px-4 py-2">
          <div className="flex items-center gap-2 min-w-0">
            <svg className="h-4 w-4 shrink-0 text-blue-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M11.42 15.17L17.25 21A2.652 2.652 0 0021 17.25l-5.877-5.877M11.42 15.17l2.496-3.03c.317-.384.74-.626 1.208-.766M11.42 15.17l-4.655 5.653a2.548 2.548 0 11-3.586-3.586l6.837-5.63m5.108-.233c.55-.164 1.163-.188 1.743-.14a4.5 4.5 0 004.486-6.336l-3.276 3.277a3.004 3.004 0 01-2.25-2.25l3.276-3.276a4.5 4.5 0 00-6.336 4.486c.091 1.076-.071 2.264-.904 2.95l-.102.085m-1.745 1.437L5.909 7.5H4.5L2.25 3.75l1.5-1.5L7.5 4.5v1.409l4.26 4.26m-1.745 1.437l1.745-1.437m6.615 8.206L15.75 15.75M4.867 19.125h.008v.008h-.008v-.008z" />
            </svg>
            <div className="flex min-w-0 flex-col">
              <span className="truncate text-xs font-semibold text-neutral-200">
                Repair Workflow — Step {activeStep} / {steps.length}
              </span>
              {currentDiagnosis && (
                <span className="flex items-center gap-1 truncate text-[10px] text-neutral-400">
                  {primaryDtcCode && (
                    <span className="font-mono text-blue-400">{primaryDtcCode}</span>
                  )}
                  <span className="truncate">{currentDiagnosis.summary}</span>
                </span>
              )}
            </div>
          </div>
          <div className="flex items-center gap-3">
            <span className="text-[10px] text-neutral-500">{remainingMin} min left</span>
            <button
              onClick={handleDismiss}
              className="text-neutral-600 transition-colors hover:text-neutral-300"
              title="Dismiss workflow"
            >
              <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>
        </div>

        {/* ── progress bar ── */}
        <div className="h-1 bg-neutral-800">
          <div
            className="h-full bg-blue-500 transition-all duration-500"
            style={{ width: `${progressPct}%` }}
          />
        </div>

        {/* ── body: step list + current step card ── */}
        <div className="flex min-h-0 flex-1 overflow-hidden">

          {/* Step list (left column) */}
          <div className="flex w-36 shrink-0 flex-col overflow-y-auto border-r border-neutral-800 py-1">
            {steps.map((step) => {
              const isDone    = step.index < activeStep;
              const isCurrent = step.index === activeStep;
              const isFuture  = step.index > activeStep;
              return (
                <div
                  key={step.index}
                  className={[
                    "flex cursor-default items-start gap-1.5 px-3 py-1.5 text-[10px] leading-snug",
                    isCurrent ? "bg-blue-950/40 font-semibold text-blue-200" : "",
                    isDone    ? "text-neutral-500" : "",
                    isFuture  ? "text-neutral-600" : "",
                  ].join(" ")}
                >
                  <span className="mt-px shrink-0 text-[9px]">
                    {isDone    ? "✓" : isCurrent ? "▶" : String(step.index)}
                  </span>
                  <span className="line-clamp-2">{step.instruction}</span>
                </div>
              );
            })}
          </div>

          {/* Current step detail (right column) */}
          {currentStep ? (
            <div className="flex flex-1 flex-col overflow-y-auto p-3 gap-2">

              {/* Instruction */}
              <p className="text-sm font-medium leading-snug text-neutral-100">
                {currentStep.instruction}
              </p>

              {/* Torque + warning row */}
              <div className="flex flex-wrap gap-2">
                {currentStep.torque_nm != null && (
                  <TorqueSpec nm={currentStep.torque_nm} />
                )}
                {currentStep.warning && (
                  <WarningCallout text={currentStep.warning} />
                )}
              </div>

              {/* Tools + time */}
              <div className="flex flex-wrap items-center gap-1.5">
                {currentStep.tools.map((t) => (
                  <ToolChip key={t} label={t} />
                ))}
                {currentStep.part_uids.length > 0 && (
                  <span className="rounded border border-blue-700/60 bg-blue-950/40 px-2 py-0.5 text-[10px] font-medium text-blue-300">
                    Part: {currentStep.part_uids[0]}
                  </span>
                )}
                {currentStep.estimated_minutes > 0 && (
                  <span className="ml-auto text-[10px] text-neutral-500">
                    ~{currentStep.estimated_minutes} min
                  </span>
                )}
              </div>

              {/* Controls */}
              <div className="mt-auto flex items-center gap-2 pt-1">
                <button
                  onClick={handleBack}
                  disabled={activeStep <= 1}
                  className="rounded-lg border border-neutral-700 px-2.5 py-1.5 text-xs text-neutral-400 transition-colors hover:border-neutral-500 hover:text-neutral-200 disabled:cursor-not-allowed disabled:opacity-30"
                >
                  ← Back
                </button>
                <button
                  onClick={() => setSkipModalOpen(true)}
                  className="rounded-lg border border-neutral-700 px-2.5 py-1.5 text-xs text-neutral-400 transition-colors hover:border-neutral-500 hover:text-neutral-200"
                >
                  Skip
                </button>
                <button
                  onClick={() => setProblemModalOpen(true)}
                  className="rounded-lg border border-red-900/60 px-2.5 py-1.5 text-xs text-red-400 transition-colors hover:border-red-700 hover:text-red-300"
                >
                  Problem
                </button>
                <button
                  onClick={handleNext}
                  disabled={!animSettled}
                  className="ml-auto flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-blue-500 disabled:cursor-wait disabled:opacity-50"
                  title={animSettled ? undefined : "Waiting for 3D animation…"}
                >
                  {isLastStep ? "Complete ✓" : "Next Step →"}
                </button>
              </div>
            </div>
          ) : (
            <div className="flex flex-1 items-center justify-center text-xs text-neutral-600">
              No step selected
            </div>
          )}
        </div>
      </div>
    </>
  );
}
