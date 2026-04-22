"use client";

import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { useSessionStore, type Diagnosis, type DtcSeverity } from "@/store/sessionStore";
import { useSceneStore, type HighlightSeverity } from "@/store/sceneStore";
import { sendBridge } from "@/hooks/useBridge";

// ── Helpers ─────────────────────────────────────────────────────────────────

const SEVERITY_CLASSES: Record<DtcSeverity, string> = {
  critical: "bg-red-900/60 text-red-300 border-red-700/40",
  high:     "bg-orange-900/60 text-orange-300 border-orange-700/40",
  medium:   "bg-yellow-900/60 text-yellow-300 border-yellow-700/40",
  low:      "bg-blue-900/60 text-blue-300 border-blue-700/40",
};

const SEVERITY_TO_HIGHLIGHT: Record<DtcSeverity, HighlightSeverity> = {
  critical: "critical",
  high:     "critical",
  medium:   "warning",
  low:      "info",
};

/** Derive a DtcSeverity from confidence + safetyCritical flag */
function deriveSeverity(d: Diagnosis): DtcSeverity {
  if (d.severity) return d.severity;
  if (d.safetyCritical) return "critical";
  if (d.confidence >= 0.85) return "low";
  if (d.confidence >= 0.65) return "medium";
  return "high";
}

// ── Confidence bar ───────────────────────────────────────────────────────────

function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  const barColor =
    value >= 0.85
      ? "bg-green-500"
      : value >= 0.65
        ? "bg-yellow-500"
        : "bg-red-500";
  const textColor =
    value >= 0.85
      ? "text-green-400"
      : value >= 0.65
        ? "text-yellow-400"
        : "text-red-400";

  return (
    <div className="mt-1.5">
      <div className="flex items-center justify-between text-[11px]">
        <span className="text-neutral-500">Confidence</span>
        <span className={`font-semibold ${textColor}`}>{pct}%</span>
      </div>
      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-neutral-800">
        <div
          className={`h-full rounded-full transition-all duration-500 ${barColor}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

// ── Correction modal ─────────────────────────────────────────────────────────

function CorrectionModal({
  diagnosis,
  onClose,
}: {
  diagnosis: Diagnosis;
  onClose: () => void;
}) {
  const [selectedAlt, setSelectedAlt] = useState<string>("");
  const [reason, setReason] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const sessionId = useSessionStore((s) => s.sessionId);

  const handleSubmit = () => {
    if (submitted) return;
    setSubmitted(true);
    sendBridge("feedback", {
      diagnosis_id: diagnosis.id,
      rating: 1,
      session_id: sessionId,
      correction: {
        alternative: selectedAlt,
        reason,
      },
    }).catch(() => {});
    setTimeout(onClose, 600);
  };

  return (
    /* Scrim */
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="w-full max-w-md rounded-xl border border-neutral-700 bg-neutral-900 p-5 shadow-2xl">
        <h3 className="text-sm font-semibold text-neutral-100">
          Disagree with diagnosis
        </h3>
        <p className="mt-0.5 text-xs text-neutral-500">
          What do you think is the real cause?
        </p>

        {/* Alternative selector */}
        {diagnosis.alternatives.length > 0 && (
          <div className="mt-4">
            <label className="mb-1.5 block text-[11px] font-medium text-neutral-400">
              Select an alternative
            </label>
            <div className="flex flex-col gap-1.5">
              {diagnosis.alternatives.map((alt, i) => {
                const label = String(alt.label ?? `Alternative ${i + 1}`);
                const conf = typeof alt.confidence === "number"
                  ? Math.round((alt.confidence as number) * 100)
                  : null;
                return (
                  <label
                    key={label}
                    className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2 transition-colors ${
                      selectedAlt === label
                        ? "border-blue-600/50 bg-blue-900/20"
                        : "border-neutral-700 bg-neutral-800/40 hover:border-neutral-600"
                    }`}
                  >
                    <input
                      type="radio"
                      name="alt"
                      value={label}
                      checked={selectedAlt === label}
                      onChange={() => setSelectedAlt(label)}
                      className="accent-blue-500"
                    />
                    <span className="flex-1 text-xs text-neutral-200">{label}</span>
                    {conf !== null && (
                      <span className="text-[10px] text-neutral-500">{conf}%</span>
                    )}
                  </label>
                );
              })}
              <label
                className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2 transition-colors ${
                  selectedAlt === "__other__"
                    ? "border-blue-600/50 bg-blue-900/20"
                    : "border-neutral-700 bg-neutral-800/40 hover:border-neutral-600"
                }`}
              >
                <input
                  type="radio"
                  name="alt"
                  value="__other__"
                  checked={selectedAlt === "__other__"}
                  onChange={() => setSelectedAlt("__other__")}
                  className="accent-blue-500"
                />
                <span className="text-xs text-neutral-400">Other (describe below)</span>
              </label>
            </div>
          </div>
        )}

        {/* Free text reason */}
        <div className="mt-3">
          <label className="mb-1.5 block text-[11px] font-medium text-neutral-400">
            Reason <span className="text-neutral-600">(optional)</span>
          </label>
          <textarea
            rows={3}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Describe your reasoning…"
            className="w-full resize-none rounded-lg border border-neutral-700 bg-neutral-800 px-3 py-2 text-xs text-neutral-200 placeholder-neutral-600 outline-none focus:border-blue-600/60 focus:ring-1 focus:ring-blue-600/20"
          />
        </div>

        {/* Actions */}
        <div className="mt-4 flex justify-end gap-2">
          <button
            onClick={onClose}
            className="rounded-lg border border-neutral-700 px-3 py-1.5 text-xs text-neutral-400 transition-colors hover:bg-neutral-800"
          >
            Cancel
          </button>
          <button
            onClick={handleSubmit}
            disabled={submitted}
            className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500 disabled:opacity-50"
          >
            {submitted ? "Submitted" : "Submit correction"}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Affected part chips ──────────────────────────────────────────────────────

function PartChips({ diagnosis }: { diagnosis: Diagnosis }) {
  const partRegistry = useSceneStore((s) => s.partRegistry);
  const highlightParts = useSceneStore((s) => s.highlightParts);
  const focusPart = useSceneStore((s) => s.focusPart);

  const uids = diagnosis.affectedPartUids ?? (
    diagnosis.rootCausePartUid ? [diagnosis.rootCausePartUid] : []
  );
  if (uids.length === 0) return null;

  const sev = deriveSeverity(diagnosis);

  return (
    <div className="mt-2.5">
      <p className="mb-1 text-[11px] font-medium text-neutral-500">Affected parts</p>
      <div className="flex flex-wrap gap-1.5">
        {uids.map((uid) => {
          const part = partRegistry.get(uid);
          return (
            <button
              key={uid}
              onClick={() => {
                highlightParts(uids, SEVERITY_TO_HIGHLIGHT[sev]);
                focusPart(uid, 1.2);
              }}
              title={uid}
              className="rounded-full border border-neutral-700 bg-neutral-800 px-2.5 py-1 text-[11px] text-neutral-300 transition-colors hover:border-blue-600/50 hover:bg-blue-900/20 hover:text-blue-300"
            >
              {part?.displayName ?? uid.split(".").pop() ?? uid}
            </button>
          );
        })}
      </div>
    </div>
  );
}

// ── Single diagnosis card ───────────────────────────────────────────────────

function DiagnosisCard({
  diagnosis,
  onDisagree,
}: {
  diagnosis: Diagnosis;
  onDisagree: () => void;
}) {
  const sessionId = useSessionStore((s) => s.sessionId);
  const sev = deriveSeverity(diagnosis);

  const handleStartRepair = () => {
    sendBridge("start_repair_workflow", {
      diagnosis_id: diagnosis.id,
      session_id: sessionId,
      root_cause_part_uid: diagnosis.rootCausePartUid,
    }).catch(() => {});
  };

  const handleMoreInfo = () => {
    sendBridge("user_message", {
      text: `I need more information about the diagnosis: ${diagnosis.summary}`,
      session_id: sessionId,
    }).catch(() => {});
  };

  return (
    <div className="rounded-xl border border-neutral-800 bg-neutral-900/80 p-4">
      {/* Title row */}
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-sm font-semibold leading-tight text-neutral-100">
          {diagnosis.summary}
        </h3>
        <span className={`mt-0.5 shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold ${SEVERITY_CLASSES[sev]}`}>
          {sev.charAt(0).toUpperCase() + sev.slice(1)}
        </span>
      </div>

      {/* Confidence bar */}
      <ConfidenceBar value={diagnosis.confidence} />

      {/* Safety warning */}
      {diagnosis.safetyCritical && (
        <div className="mt-2 flex items-center gap-1.5 rounded-lg bg-red-950/40 px-2.5 py-1.5 text-[11px] text-red-300">
          <svg className="h-3.5 w-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
          </svg>
          Safety-critical — confirm before proceeding
        </div>
      )}

      {/* Evidence */}
      {diagnosis.evidence.length > 0 && (
        <div className="mt-3">
          <p className="mb-1 text-[11px] font-medium text-neutral-500">Evidence</p>
          <ul className="space-y-0.5">
            {diagnosis.evidence.map((e, i) => (
              <li key={i} className="flex items-start gap-1.5 text-xs text-neutral-400">
                <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-neutral-600" />
                {e}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Affected part chips */}
      <PartChips diagnosis={diagnosis} />

      {/* Recommended action */}
      {diagnosis.recommendedAction && (
        <div className="mt-3 rounded-lg bg-neutral-800/60 px-3 py-2">
          <p className="text-[11px] font-medium text-neutral-500">Recommended action</p>
          <p className="mt-0.5 text-xs text-neutral-300">{diagnosis.recommendedAction}</p>
        </div>
      )}

      {/* Action buttons */}
      <div className="mt-3.5 flex gap-2">
        <button
          onClick={handleStartRepair}
          className="flex-1 rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white transition-colors hover:bg-blue-500"
        >
          Start Repair
        </button>
        <button
          onClick={onDisagree}
          className="rounded-lg border border-neutral-700 px-3 py-2 text-xs text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-200"
        >
          I disagree
        </button>
        <button
          onClick={handleMoreInfo}
          className="rounded-lg border border-neutral-700 px-3 py-2 text-xs text-neutral-400 transition-colors hover:bg-neutral-800 hover:text-neutral-200"
        >
          More info
        </button>
      </div>
    </div>
  );
}

// ── DiagnosisPanel ──────────────────────────────────────────────────────────

export function DiagnosisPanel() {
  const diagnoses = useSessionStore((s) => s.diagnoses);
  const setDiagnoses = useSessionStore((s) => s.setDiagnoses);
  const [disagreeId, setDisagreeId] = useState<string | null>(null);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
  } | null>(null);

  const onHeaderPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest("button")) return;
    dragRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      originX: offset.x,
      originY: offset.y,
    };
    setDragging(true);
    e.preventDefault();
  };

  useEffect(() => {
    if (!dragging) return;

    const onPointerMove = (e: PointerEvent) => {
      const drag = dragRef.current;
      if (!drag || e.pointerId !== drag.pointerId) return;
      setOffset({
        x: drag.originX + (e.clientX - drag.startX),
        y: drag.originY + (e.clientY - drag.startY),
      });
    };

    const onPointerEnd = (e: PointerEvent) => {
      const drag = dragRef.current;
      if (!drag || e.pointerId !== drag.pointerId) return;
      dragRef.current = null;
      setDragging(false);
    };

    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerEnd);
    window.addEventListener("pointercancel", onPointerEnd);

    return () => {
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerEnd);
      window.removeEventListener("pointercancel", onPointerEnd);
    };
  }, [dragging]);

  const disagreeingDiagnosis = diagnoses.find((d) => d.id === disagreeId) ?? null;
  if (diagnoses.length === 0) return null;

  return (
    <>
      {/* Floating panel */}
      <div
        className="pointer-events-auto w-80 rounded-xl border border-neutral-800 bg-neutral-950/95 shadow-2xl backdrop-blur-sm"
        style={{ transform: `translate3d(${offset.x}px, ${offset.y}px, 0)` }}
      >
        {/* Header */}
        <div
          onPointerDown={onHeaderPointerDown}
          className={`flex touch-none select-none items-center justify-between border-b border-neutral-800 px-4 py-2.5 ${
            dragging ? "cursor-grabbing" : "cursor-grab"
          }`}
        >
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold text-neutral-100">Diagnoses</span>
            <span className="rounded-full bg-blue-700/50 px-1.5 py-0.5 text-[10px] font-bold text-blue-200">
              {diagnoses.length}
            </span>
          </div>
          <button
            onClick={() => setDiagnoses([])}
            className="rounded p-1 text-neutral-600 transition-colors hover:bg-neutral-800 hover:text-neutral-300"
            aria-label="Dismiss diagnoses"
          >
            <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>

        {/* Cards */}
        <div className="max-h-[70vh] overflow-y-auto p-3 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-neutral-800">
          <div className="flex flex-col gap-3">
            {diagnoses.map((d) => (
              <DiagnosisCard
                key={d.id}
                diagnosis={d}
                onDisagree={() => setDisagreeId(d.id)}
              />
            ))}
          </div>
        </div>
      </div>

      {/* Correction modal — rendered outside the panel so it can cover everything */}
      {disagreeingDiagnosis && (
        <CorrectionModal
          diagnosis={disagreeingDiagnosis}
          onClose={() => setDisagreeId(null)}
        />
      )}
    </>
  );
}
