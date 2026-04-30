"use client";

import { useState } from "react";
import { useSessionStore, type Diagnosis, type DtcSeverity, type DiagnosisStatus } from "@/store/sessionStore";
import { useSceneStore, type HighlightSeverity } from "@/store/sceneStore";
import { sendBridge } from "@/hooks/useBridge";
import { CorrectionModal } from "./CorrectionModal";

// ── Helpers ─────────────────────────────────────────────────────────────────

const SEVERITY_CLASSES: Record<DtcSeverity, string> = {
  critical: "bg-[#1a0000] text-brand-critical border-brand-critical/60",
  high:     "bg-[#1a0800] text-brand-warning border-brand-warning/60",
  medium:   "bg-[#1a1400] text-brand-gold border-brand-gold/60",
  low:      "bg-[#001a1a] text-brand-accent border-brand-accent/40",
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
      ? "bg-brand-lime"
      : value >= 0.65
        ? "bg-brand-gold"
        : "bg-brand-critical";
  const textColor =
    value >= 0.85
      ? "text-brand-lime"
      : value >= 0.65
        ? "text-brand-gold"
        : "text-brand-critical";

  return (
    <div className="mt-1.5">
      <div className="flex items-center justify-between text-[11px]">
        <span className="text-brand-muted">Confidence</span>
        <span className={`font-mono font-semibold ${textColor}`}>{pct}%</span>
      </div>
      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-brand-border">
        <div
          className={`h-full rounded-full transition-all duration-500 ${barColor}`}
          style={{ width: `${pct}%` }}
        />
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
      <p className="mb-1 text-[11px] font-medium text-brand-muted">Affected parts</p>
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
              className="rounded-full border border-brand-border bg-brand-surface px-2.5 py-1 text-[11px] text-brand-text transition-colors hover:border-brand-accent/50 hover:bg-[#001a1a] hover:text-brand-accent"
            >
              {part?.displayName ?? uid.split(".").pop() ?? uid}
            </button>
          );
        })}
      </div>
    </div>
  );
}

// ── Status-specific overlays ─────────────────────────────────────────────────

function InRepairOverlay() {
  return (
    <div className="mt-3.5 flex items-center gap-2 rounded-lg bg-[#001a1a] px-3 py-2.5">
      <span className="relative flex h-2.5 w-2.5 shrink-0">
        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-brand-accent opacity-75" />
        <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-brand-accent" />
      </span>
      <span className="text-xs text-brand-accent">Repair in progress — see Workflow panel</span>
    </div>
  );
}

function ResolvedOverlay() {
  return (
    <div className="mt-3.5 flex items-center gap-2 rounded-lg bg-[#021400] px-3 py-2.5">
      <svg className="h-4 w-4 shrink-0 text-brand-lime" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
        <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
      </svg>
      <span className="text-xs text-brand-lime">Repair completed successfully</span>
    </div>
  );
}

function RejectedAlternatives({
  diagnosis,
  onStartRepair,
}: {
  diagnosis: Diagnosis;
  onStartRepair: (altPartUid: string) => void;
}) {
  const sessionId = useSessionStore((s) => s.sessionId);
  const setAssistantMode = useSessionStore((s) => s.setAssistantMode);

  const alts = diagnosis.alternatives ?? [];

  const handleRescan = () => {
    sendBridge("scan_request", { scan_type: "full", session_id: sessionId }).catch(() => {});
    setAssistantMode("chat");
  };

  return (
    <div className="mt-3.5 space-y-2">
      <p className="text-[11px] font-medium text-brand-muted">
        {alts.length > 0 ? "Try an alternative diagnosis:" : "No alternatives — consider a re-scan."}
      </p>
      {alts.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {alts.map((alt, i) => {
            const uid = (alt.root_cause_part_uid ?? alt.part_uid ?? "") as string;
            const label = (alt.summary ?? alt.display_name ?? uid.split(".").pop() ?? `Alt ${i + 1}`) as string;
            const conf = typeof alt.confidence === "number"
              ? `${Math.round((alt.confidence as number) * 100)}%`
              : null;
            return (
              <button
                key={i}
                onClick={() => uid && onStartRepair(uid)}
                className="flex items-center gap-1.5 rounded-full border border-brand-border bg-brand-surface px-2.5 py-1 text-[11px] text-brand-text transition-colors hover:border-brand-warning/50 hover:bg-[#1a0800] hover:text-brand-warning"
              >
                {label}
                {conf && <span className="text-brand-muted">{conf}</span>}
              </button>
            );
          })}
        </div>
      )}
      <button
        onClick={handleRescan}
        className="text-[11px] text-brand-muted underline underline-offset-2 transition-colors hover:text-brand-text"
      >
        Re-run scan
      </button>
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
  const setAssistantMode = useSessionStore((s) => s.setAssistantMode);
  const updateDiagnosisStatus = useSessionStore((s) => s.updateDiagnosisStatus);
  const setWorkflowDiagnosisId = useSessionStore((s) => s.setWorkflowDiagnosisId);

  const sev = deriveSeverity(diagnosis);
  const status: DiagnosisStatus = diagnosis.status ?? "active";

  const handleStartRepair = (overridePartUid?: string) => {
    updateDiagnosisStatus(diagnosis.id, "in_repair");
    setWorkflowDiagnosisId(diagnosis.id);
    sendBridge("start_repair_workflow", {
      diagnosis_id: diagnosis.id,
      session_id: sessionId,
      root_cause_part_uid: overridePartUid ?? diagnosis.rootCausePartUid,
    }).catch(() => {});
  };

  const handleMoreInfo = () => {
    sendBridge("user_message", {
      text: `I need more information about the diagnosis: ${diagnosis.summary}`,
      session_id: sessionId,
    }).catch(() => {});
    setAssistantMode("chat");
  };

  // ── Badge ─────────────────────────────────────────────────────
  const badge =
    status === "resolved" ? (
      <span className="mt-0.5 shrink-0 rounded border border-brand-lime/50 bg-[#021400] px-1.5 py-0.5 text-[10px] font-semibold text-brand-lime">
        Resolved ✓
      </span>
    ) : status === "rejected" ? (
      <span className="mt-0.5 shrink-0 rounded border border-brand-border bg-brand-surface px-1.5 py-0.5 text-[10px] font-semibold text-brand-muted">
        Rejected
      </span>
    ) : status === "in_repair" ? (
      <span className="mt-0.5 shrink-0 rounded border border-brand-accent/50 bg-[#001a1a] px-1.5 py-0.5 text-[10px] font-semibold text-brand-accent">
        In Repair
      </span>
    ) : (
      <span className={`mt-0.5 shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold ${SEVERITY_CLASSES[sev]}`}>
        {sev.charAt(0).toUpperCase() + sev.slice(1)}
      </span>
    );

  // ── Card border accent ────────────────────────────────────────
  const borderClass =
    status === "resolved" ? "border-l-2 border-l-brand-lime border-brand-border"
    : status === "rejected" ? "border-brand-border"
    : "border-brand-border";

  return (
    <div className={`rounded-xl border bg-brand-surface/80 p-4 transition-opacity ${borderClass} ${status === "in_repair" ? "opacity-60" : ""}`}>
      {/* Title row */}
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-sm font-semibold leading-tight text-brand-text">
          {diagnosis.summary}
        </h3>
        {badge}
      </div>

      {/* Confidence bar */}
      <ConfidenceBar value={diagnosis.confidence} />

      {/* Safety warning */}
      {diagnosis.safetyCritical && (
        <div className="mt-2 flex items-center gap-1.5 rounded-lg bg-[#1a0000] px-2.5 py-1.5 text-[11px] text-brand-critical">
          <svg className="h-3.5 w-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
          </svg>
          Safety-critical — confirm before proceeding
        </div>
      )}

      {/* Evidence */}
      {diagnosis.evidence.length > 0 && (
        <div className="mt-3">
          <p className="mb-1 text-[11px] font-medium text-brand-muted">Evidence</p>
          <ul className="space-y-0.5">
            {diagnosis.evidence.map((e, i) => (
              <li key={i} className="flex items-start gap-1.5 text-xs text-brand-muted">
                <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-brand-muted" />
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
        <div className="mt-3 rounded-lg bg-brand-surface/60 px-3 py-2">
          <p className="text-[11px] font-medium text-brand-muted">Recommended action</p>
          <p className="mt-0.5 text-xs text-brand-text">{diagnosis.recommendedAction}</p>
        </div>
      )}

      {/* Status-specific bottom section */}
      {status === "in_repair" && <InRepairOverlay />}
      {status === "resolved" && <ResolvedOverlay />}
      {status === "rejected" && (
        <RejectedAlternatives
          diagnosis={diagnosis}
          onStartRepair={(uid) => handleStartRepair(uid)}
        />
      )}

      {/* Action buttons — only shown when active */}
      {status === "active" && (
        <div className="mt-3.5 flex gap-2">
          <button
            onClick={() => handleStartRepair()}
            className="flex-1 rounded-lg bg-brand-accent px-3 py-2 text-xs font-semibold text-black transition-colors hover:bg-brand-accent/90"
          >
            Start Repair
          </button>
          <button
            onClick={onDisagree}
            className="rounded-lg border border-brand-border px-3 py-2 text-xs text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
          >
            I disagree
          </button>
          <button
            onClick={handleMoreInfo}
            className="rounded-lg border border-brand-border px-3 py-2 text-xs text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
          >
            More info
          </button>
        </div>
      )}
    </div>
  );
}

// ── DiagnosisPanel ──────────────────────────────────────────────────────────

export function DiagnosisPanel() {
  const diagnoses = useSessionStore((s) => s.diagnoses);
  const setDiagnoses = useSessionStore((s) => s.setDiagnoses);
  const [disagreeId, setDisagreeId] = useState<string | null>(null);

  const disagreeingDiagnosis = diagnoses.find((d) => d.id === disagreeId) ?? null;

  return (
    <>
      <div className="flex h-full min-h-0 flex-col bg-brand-black">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-brand-border px-4 py-3">
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold text-brand-text">Diagnoses</span>
            <span className="rounded-full bg-brand-accent/20 px-1.5 py-0.5 text-[10px] font-bold text-brand-accent">
              {diagnoses.length}
            </span>
          </div>
          {diagnoses.length > 0 && (
            <button
              onClick={() => setDiagnoses([])}
              className="rounded-lg border border-brand-border px-2 py-1 text-xs text-brand-muted transition-colors hover:border-brand-border/60 hover:bg-brand-surface hover:text-brand-text"
            >
              Clear
            </button>
          )}
        </div>

        {/* Cards */}
        <div className="min-h-0 flex-1 overflow-y-auto p-3 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-brand-border">
          {diagnoses.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 px-6 text-center text-brand-muted">
              <svg
                className="h-8 w-8 opacity-40"
                fill="none"
                viewBox="0 0 24 24"
                stroke="currentColor"
                strokeWidth={1.5}
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M9.75 3.104v5.714a2.25 2.25 0 01-.659 1.591L5 14.5M9.75 3.104c.251.023.501.05.75.082m-.75-.082a24.301 24.301 0 00-4.5 0m4.5 0v.006m5.25-.006v5.714c0 .597.237 1.17.659 1.591L19.75 14.5m-4.75-11.396c-.251.023-.501.05-.75.082m.75-.082a24.301 24.301 0 014.5 0m-4.5 0v.006M5 14.5h14.75m-14.75 0l-.7 1.22a2.25 2.25 0 001.95 3.375h11.25a2.25 2.25 0 001.95-3.375l-.7-1.22"
                />
              </svg>
              <p className="text-sm font-medium text-brand-muted">
                Run a scan to generate diagnoses
              </p>
              <p className="text-xs leading-relaxed text-brand-muted/70">
                Root-cause findings will appear here after AutoDiag analyzes the scan.
              </p>
            </div>
          ) : (
            <div className="flex flex-col gap-3">
              {diagnoses.map((d) => (
                <DiagnosisCard
                  key={d.id}
                  diagnosis={d}
                  onDisagree={() => setDisagreeId(d.id)}
                />
              ))}
            </div>
          )}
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
