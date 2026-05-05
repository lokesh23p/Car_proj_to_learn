"use client";

import { useState } from "react";
import { useSessionStore, type Diagnosis } from "@/store/sessionStore";
import { sendBridge } from "@/hooks/useBridge";
import { surfaceTokens } from "@/styles/tokens";

/**
 * Modal for technician correction. Sends feedback with wrong_part_uid /
 * correct_part_uid so the backend can update CAUSED_BY edge weights.
 *
 * Props:
 *   diagnosis  – the Diagnosis the technician disagrees with
 *   onClose    – called when the modal should be dismissed (cancel or after submit)
 *   onSubmit   – optional callback with the raw bridge response (for weight display)
 */
export function CorrectionModal({
  diagnosis,
  onClose,
  onSubmit,
}: {
  diagnosis: Diagnosis;
  onClose: () => void;
  onSubmit?: (resp: Record<string, unknown>) => void;
}) {
  // Store the index of the selected alternative (-1 = "Other")
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);
  const [reason, setReason] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const sessionId = useSessionStore((s) => s.sessionId);

  const selectedAlt =
    selectedIdx !== null && selectedIdx >= 0
      ? diagnosis.alternatives[selectedIdx]
      : null;

  // Extract the part_uid from the selected alternative (backend uses snake_case,
  // frontend store camelCase — try both).
  const correctPartUid: string =
    selectedAlt != null
      ? String(
          (selectedAlt as Record<string, unknown>).partUid ??
            (selectedAlt as Record<string, unknown>).part_uid ??
            "",
        )
      : "";

  const wrongPartUid = diagnosis.rootCausePartUid ?? "";

  const handleSubmit = async () => {
    if (submitted) return;
    setSubmitted(true);
    try {
      const resp = await sendBridge("feedback", {
        diagnosis_id: diagnosis.id,
        rating: 1,
        session_id: sessionId,
        correction: {
          wrong_part_uid: wrongPartUid,
          correct_part_uid: correctPartUid,
          reason,
        },
      });
      onSubmit?.(resp.result ?? {});
    } catch {
      // fire-and-forget on network error
    }
    setTimeout(onClose, 600);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        className="w-full max-w-md rounded-xl border p-5 shadow-2xl"
        style={{
          backgroundColor: surfaceTokens.overlay,
          borderColor: surfaceTokens.floating,
        }}
      >
        <h3 className="text-sm font-semibold text-brand-text">
          Disagree with diagnosis
        </h3>
        <p className="mt-0.5 text-xs text-brand-muted">
          What do you think is the real cause?
        </p>

        {/* Alternative selector */}
        {diagnosis.alternatives.length > 0 && (
          <div className="mt-4">
            <label className="mb-1.5 block text-[11px] font-medium text-brand-muted">
              Select an alternative
            </label>
            <div className="flex flex-col gap-1.5">
              {diagnosis.alternatives.map((alt, i) => {
                const label = String(
                  (alt as Record<string, unknown>).label ??
                    (alt as Record<string, unknown>).summary ??
                    `Alternative ${i + 1}`,
                );
                const conf =
                  typeof (alt as Record<string, unknown>).confidence === "number"
                    ? Math.round(
                        ((alt as Record<string, unknown>).confidence as number) * 100,
                      )
                    : null;
                return (
                  <label
                    key={i}
                    className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2 transition-colors ${
                      selectedIdx === i
                        ? "border-brand-accent/50 bg-[#001a1a]"
                        : "border-brand-border bg-brand-surface/40 hover:border-brand-border/60"
                    }`}
                  >
                    <input
                      type="radio"
                      name="alt"
                      value={i}
                      checked={selectedIdx === i}
                      onChange={() => setSelectedIdx(i)}
                      className="accent-[#00FFFF]"
                    />
                    <span className="flex-1 text-xs text-brand-text">{label}</span>
                    {conf !== null && (
                      <span className="font-mono text-[10px] text-brand-muted">{conf}%</span>
                    )}
                  </label>
                );
              })}
              {/* "Other" option */}
              <label
                className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2 transition-colors ${
                  selectedIdx === -1
                    ? "border-brand-accent/50 bg-[#001a1a]"
                    : "border-brand-border bg-brand-surface/40 hover:border-brand-border/60"
                }`}
              >
                <input
                  type="radio"
                  name="alt"
                  value={-1}
                  checked={selectedIdx === -1}
                  onChange={() => setSelectedIdx(-1)}
                  className="accent-[#00FFFF]"
                />
                <span className="text-xs text-brand-muted">
                  Other (describe below)
                </span>
              </label>
            </div>
          </div>
        )}

        {/* Free text reason */}
        <div className="mt-3">
          <label className="mb-1.5 block text-[11px] font-medium text-brand-muted">
            Reason{" "}
            <span className="text-brand-muted/60">(optional)</span>
          </label>
          <textarea
            rows={3}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Describe your reasoning…"
            className="w-full resize-none rounded-lg border border-brand-border bg-brand-black px-3 py-2 text-xs text-brand-text placeholder-brand-muted/60 outline-none focus:border-brand-accent/60 focus:ring-1 focus:ring-brand-accent/20"
          />
        </div>

        {/* Actions */}
        <div className="mt-4 flex justify-end gap-2">
          <button
            onClick={onClose}
            className="rounded-lg border border-brand-border px-3 py-1.5 text-xs text-brand-muted transition-colors hover:bg-brand-surface"
          >
            Cancel
          </button>
          <button
            onClick={handleSubmit}
            disabled={submitted}
            className="rounded-lg bg-brand-accent px-3 py-1.5 text-xs font-semibold text-black transition-colors hover:bg-brand-accent/90 disabled:opacity-50"
          >
            {submitted ? "Submitted" : "Submit correction"}
          </button>
        </div>
      </div>
    </div>
  );
}
