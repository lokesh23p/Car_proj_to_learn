"use client";

import { useSessionStore, type ConfirmationAlternative } from "@/store/sessionStore";
import { sendBridge } from "@/hooks/useBridge";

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
      ? "bg-neutral-700"
      : alt.confidence >= 0.85
        ? "bg-green-500"
        : alt.confidence >= 0.65
          ? "bg-yellow-500"
          : "bg-red-500";

  return (
    <button
      onClick={onClick}
      className={`flex flex-col gap-2 rounded-xl border p-4 text-left transition-all hover:scale-[1.01] ${
        isPrimary
          ? "border-blue-600/50 bg-blue-950/30 hover:border-blue-500/70 hover:bg-blue-950/50"
          : "border-neutral-700 bg-neutral-900/60 hover:border-neutral-600 hover:bg-neutral-800/60"
      }`}
    >
      {/* Badge row */}
      <div className="flex items-center justify-between">
        <span
          className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
            isPrimary
              ? "bg-blue-800/60 text-blue-200"
              : "bg-neutral-800 text-neutral-400"
          }`}
        >
          {isPrimary ? "Primary" : "Alternative"}
        </span>
        {pct !== null && (
          <span
            className={`text-[11px] font-bold ${
              (alt.confidence ?? 0) >= 0.85
                ? "text-green-400"
                : (alt.confidence ?? 0) >= 0.65
                  ? "text-yellow-400"
                  : "text-red-400"
            }`}
          >
            {pct}%
          </span>
        )}
      </div>

      {/* Label */}
      <p className="text-sm font-semibold leading-snug text-neutral-100">
        {alt.label}
      </p>

      {/* Description */}
      {alt.description && (
        <p className="text-xs text-neutral-500">{alt.description}</p>
      )}

      {/* Mini confidence bar */}
      {pct !== null && (
        <div className="h-1 w-full overflow-hidden rounded-full bg-neutral-800">
          <div
            className={`h-full rounded-full ${barColor}`}
            style={{ width: `${pct}%` }}
          />
        </div>
      )}

      {/* CTA hint */}
      <span
        className={`text-[11px] font-medium ${
          isPrimary ? "text-blue-400" : "text-neutral-500"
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
  };

  // First alternative is treated as the primary diagnosis
  const [primary, ...rest] = req.alternatives;
  // Show at most 2 alternatives alongside the primary
  const alts = rest.slice(0, 2);

  return (
    /* Full-screen scrim — pointer-events-auto so it blocks the 3D canvas */
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm">
      <div className="w-full max-w-2xl rounded-2xl border border-neutral-700 bg-neutral-950 p-6 shadow-2xl">
        {/* Header */}
        <div className="mb-1 flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-full bg-yellow-800/60">
            <svg
              className="h-4 w-4 text-yellow-300"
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
            <h2 className="text-sm font-semibold text-neutral-100">
              Technician confirmation required
            </h2>
            <p className="text-[11px] text-neutral-500">
              Agent confidence is between 65–85% — your input unblocks the workflow
            </p>
          </div>
        </div>

        {/* Question */}
        <p className="mt-3 rounded-lg bg-neutral-900 px-4 py-3 text-sm text-neutral-300">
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
          <p className="text-[11px] text-neutral-600">
            Click a card to select and continue
          </p>
          <button
            onClick={() => respond(null, false)}
            className="rounded-lg border border-neutral-800 px-3 py-1.5 text-xs text-neutral-500 transition-colors hover:bg-neutral-900 hover:text-neutral-300"
          >
            None of these — I&apos;ll decide manually
          </button>
        </div>
      </div>
    </div>
  );
}
