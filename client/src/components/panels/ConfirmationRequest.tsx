"use client";

import { useEffect } from "react";
import { useSessionStore, type ConfirmationAlternative } from "@/store/sessionStore";
import { sendBridge } from "@/hooks/useBridge";
import { surfaceTokens } from "@/styles/tokens";

// ── Alternative card ─────────────────────────────────────────────────────────

function AltCard({
  alt,
  isPrimary,
  onClick,
}: {
  alt: ConfirmationAlternative;
  isPrimary: boolean;
  onClick: () => void;
}) {
  const pct = alt.confidence !== undefined ? Math.round(alt.confidence * 100) : null;
  const barColor =
    alt.confidence === undefined
      ? "bg-brand-border"
      : alt.confidence >= 0.85
        ? "bg-brand-lime"
        : alt.confidence >= 0.65
          ? "bg-brand-gold"
          : "bg-brand-critical";

  return (
    <button
      onClick={onClick}
      className={`flex flex-col gap-2 rounded-xl border p-4 text-left transition-all hover:scale-[1.01] ${
        isPrimary
          ? "border-brand-accent/50 bg-[#001a1a] hover:border-brand-accent/70"
          : "border-brand-border bg-brand-surface/60 hover:border-brand-border/60 hover:bg-brand-surface/80"
      }`}
    >
      {/* Badge row */}
      <div className="flex items-center justify-between">
        <span
          className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
            isPrimary
              ? "bg-brand-accent/20 text-brand-accent"
              : "bg-brand-surface text-brand-muted"
          }`}
        >
          {isPrimary ? "Primary" : "Alternative"}
        </span>
        {pct !== null && (
          <span
            className={`font-mono text-[11px] font-bold ${
              (alt.confidence ?? 0) >= 0.85
                ? "text-brand-lime"
                : (alt.confidence ?? 0) >= 0.65
                  ? "text-brand-gold"
                  : "text-brand-critical"
            }`}
          >
            {pct}%
          </span>
        )}
      </div>

      {/* Label */}
      <p className="text-sm font-semibold leading-snug text-brand-text">
        {alt.label}
      </p>

      {/* Description */}
      {alt.description && (
        <p className="text-xs text-brand-muted">{alt.description}</p>
      )}

      {/* Mini confidence bar */}
      {pct !== null && (
        <div className="h-1 w-full overflow-hidden rounded-full bg-brand-border">
          <div
            className={`h-full rounded-full ${barColor}`}
            style={{ width: `${pct}%` }}
          />
        </div>
      )}

      {/* CTA hint */}
      <span
        className={`text-[11px] font-medium ${
          isPrimary ? "text-brand-accent" : "text-brand-muted"
        }`}
      >
        {isPrimary ? "Confirm primary →" : `Use this alternative →`}
      </span>
    </button>
  );
}

// ── ConfirmationGate ─────────────────────────────────────────────────────────

/**
 * Blocking modal overlay shown when the backend emits request_confirmation
 * (agent confidence is 0.65–0.85 — requires technician sign-off).
 *
 * Exported as `ConfirmationGate` to avoid name collision with the
 * `ConfirmationRequest` type from sessionStore.
 */
export function ConfirmationGate() {
  const req = useSessionStore((s) => s.requestConfirmation);
  const setReq = useSessionStore((s) => s.setRequestConfirmation);
  const sessionId = useSessionStore((s) => s.sessionId);
  const addMessage = useSessionStore((s) => s.addMessage);
  const enterDiagnosisReview = useSessionStore((s) => s.enterDiagnosisReview);

  useEffect(() => {
    if (!req) return;
    const blockEscape = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener("keydown", blockEscape, true);
    return () => window.removeEventListener("keydown", blockEscape, true);
  }, [req]);

  if (!req) return null;

  const respond = (alt: ConfirmationAlternative | null, confirmed: boolean) => {
    sendBridge("confirmation_response", {
      request_id: req.requestId,
      confirmed,
      selected_alternative: alt?.label ?? null,
      selected_part_uid: alt?.partUid ?? null,
      session_id: sessionId,
    }).catch(() => {});

    addMessage({
      id: `m-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      role: "system",
      text: confirmed
        ? `Confirmed: ${alt?.label ?? "primary diagnosis"}`
        : "Confirmation skipped — technician will decide manually",
      timestamp: Date.now(),
    });

    setReq(null);
    enterDiagnosisReview();
  };

  // First alternative is treated as the primary diagnosis
  const [primary, ...rest] = req.alternatives;
  // Show at most 2 alternatives alongside the primary
  const alts = rest.slice(0, 2);

  return (
    /* Full-screen scrim — pointer-events-auto so it blocks the 3D canvas */
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm">
      <div
        className="w-full max-w-2xl rounded-2xl border p-6 shadow-2xl"
        style={{
          backgroundColor: surfaceTokens.overlay,
          borderColor: surfaceTokens.floating,
        }}
      >
        {/* Header */}
        <div className="mb-1 flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-full bg-brand-warning/20">
            <svg
              className="h-4 w-4 text-brand-warning"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth={2}
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z"
              />
            </svg>
          </div>
          <div>
            <h2 className="text-sm font-semibold text-brand-text">
              Technician confirmation required
            </h2>
            <p className="text-[11px] text-brand-muted">
              Agent confidence is between 65–85% — your input unblocks the workflow
            </p>
          </div>
        </div>

        {/* Question */}
        <p className="mt-3 rounded-lg bg-brand-surface px-4 py-3 text-sm text-brand-text">
          {req.question}
        </p>

        {/* Alternatives grid */}
        <div
          className={`mt-4 grid gap-3 ${
            alts.length === 0
              ? "grid-cols-1"
              : alts.length === 1
                ? "grid-cols-2"
                : "grid-cols-3"
          }`}
        >
          {primary && (
            <AltCard
              alt={primary}
              isPrimary
              onClick={() => respond(primary, true)}
            />
          )}
          {alts.map((alt) => (
            <AltCard
              key={alt.label}
              alt={alt}
              isPrimary={false}
              onClick={() => respond(alt, true)}
            />
          ))}
        </div>

        {/* Footer */}
        <div className="mt-4 flex items-center justify-between">
          <p className="text-[11px] text-brand-muted">
            Click a card to select and continue
          </p>
          <button
            onClick={() => respond(null, false)}
            className="rounded-lg border border-brand-border px-3 py-1.5 text-xs text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
          >
            None of these — I&apos;ll decide manually
          </button>
        </div>
      </div>
    </div>
  );
}
