"use client";

import { useState } from "react";
import { useSessionStore, type Diagnosis, type DtcSeverity, type DiagnosisStatus } from "@/store/sessionStore";
import { useSceneStore, type HighlightSeverity } from "@/store/sceneStore";
import { sendBridge } from "@/hooks/useBridge";
import { CorrectionModal } from "./CorrectionModal";
import { surfaceTokens, statusTokens } from "@/styles/tokens";
import {
  diagnosisEvidenceView,
  diagnosisSeverityDisplay,
  visibleDiagnosisEvidence,
  type DiagnosisEvidenceView,
} from "./diagnosisCardMetrics";

// ── Helpers ─────────────────────────────────────────────────────────────────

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
  const clampedPct = Math.max(0, Math.min(100, pct));
  const maskPct = Math.max(1, clampedPct);

  return (
    <div className="mt-3 grid grid-cols-[auto_minmax(4rem,1fr)_3rem] items-center gap-2">
      <span className="text-[11px] font-medium text-brand-muted">Confidence</span>
      <div
        className="h-2 w-full overflow-hidden rounded-full"
        style={{
          background: `linear-gradient(90deg, ${statusTokens.critical} 0%, ${statusTokens.warning} 50%, ${statusTokens.ok} 100%)`,
        }}
      >
        <div
          className="h-full transition-all duration-500"
          style={{
            width: `${maskPct}%`,
            backgroundColor: "transparent",
            boxShadow: `999px 0 0 999px ${surfaceTokens.overlay}`,
          }}
        />
      </div>
      <span className="text-right font-mono text-xs font-semibold tabular-nums text-brand-text">{clampedPct}%</span>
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
      <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-wide text-brand-muted">Affected parts</p>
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
              className="diagnosis-chip rounded-full border px-2.5 py-1 text-[11px] font-medium text-brand-text shadow-sm transition-colors hover:border-brand-accent/50 hover:text-brand-accent"
              style={{
                backgroundColor: surfaceTokens.elevated,
                borderColor: surfaceTokens.overlay,
              }}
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
    <div className="mt-3 flex items-center gap-2 text-xs text-brand-accent">
      <span className="relative flex h-2 w-2 shrink-0">
        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-brand-accent opacity-75" />
        <span className="relative inline-flex h-2 w-2 rounded-full bg-brand-accent" />
      </span>
      <span>Repair in progress — see Workflow panel</span>
    </div>
  );
}

const DTC_EVIDENCE_CLASSES: Record<DtcSeverity, string> = {
  critical: "border-brand-critical/50 bg-[#041218] text-brand-critical",
  high: "border-brand-warning/50 bg-[#031014] text-brand-warning",
  medium: "border-brand-gold/50 bg-[#020E12] text-brand-gold",
  low: "border-brand-accent/40 bg-[#001a1a] text-brand-accent",
};

function EvidenceChip({ evidence }: { evidence: DiagnosisEvidenceView }) {
  if (evidence.type === "dtc") {
    const severity = evidence.severity ?? "low";
    return (
      <span
        className={`inline-flex max-w-full items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] ${DTC_EVIDENCE_CLASSES[severity]}`}
      >
        <span aria-hidden="true">●</span>
        <span className="font-mono font-semibold">{evidence.code}</span>
        {evidence.severity && <span className="font-mono text-[10px] opacity-80">[{evidence.severity}]</span>}
      </span>
    );
  }

  if (evidence.type === "sensor") {
    return (
      <span className="diagnosis-chip inline-flex max-w-full items-center gap-1.5 rounded-full border border-brand-border bg-brand-surface/70 px-2.5 py-1 text-[11px] text-brand-text">
        <span className="text-brand-accent" aria-hidden="true">⚡</span>
        <span className="truncate font-mono">{evidence.text}</span>
      </span>
    );
  }

  return (
    <span className="diagnosis-chip inline-flex max-w-full rounded-full border border-brand-border/70 bg-brand-black/40 px-2.5 py-1 text-[11px] italic text-brand-muted">
      {evidence.text}
    </span>
  );
}

function ResolvedOverlay() {
  return (
    <div className="mt-3.5 flex items-center gap-2 rounded-lg bg-[#041218] px-3 py-2.5">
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
  onRequestAssistantOpen,
}: {
  diagnosis: Diagnosis;
  onStartRepair: (altPartUid: string) => void;
  onRequestAssistantOpen?: () => void;
}) {
  const sessionId = useSessionStore((s) => s.sessionId);

  const alts = diagnosis.alternatives ?? [];

  const handleRescan = () => {
    sendBridge("scan_request", { scan_type: "full", session_id: sessionId }).catch(() => {});
    onRequestAssistantOpen?.();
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
                className="diagnosis-chip flex items-center gap-1.5 rounded-full border border-brand-border bg-brand-surface px-2.5 py-1 text-[11px] text-brand-text transition-colors hover:border-brand-warning/50 hover:bg-[#031014] hover:text-brand-warning"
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
  onRequestAssistantOpen,
}: {
  diagnosis: Diagnosis;
  onDisagree: () => void;
  onRequestAssistantOpen?: () => void;
}) {
  const sessionId        = useSessionStore((s) => s.sessionId);
  const setAwaitingReplan = useSessionStore((s) => s.setAwaitingReplan);

  const sev = deriveSeverity(diagnosis);
  const status: DiagnosisStatus = diagnosis.status ?? "active";
  const severity = diagnosisSeverityDisplay(sev);
  const [evidenceExpanded, setEvidenceExpanded] = useState(false);
  const [starting, setStarting] = useState(false);
  const visibleEvidence = visibleDiagnosisEvidence(diagnosis.evidence, evidenceExpanded);

  const handleStartRepair = (overridePartUid?: string) => {
    setStarting(true);
    setAwaitingReplan(true);
    sendBridge("start_repair_workflow", {
      diagnosis_id: diagnosis.id,
      session_id: sessionId,
      root_cause_part_uid: overridePartUid ?? diagnosis.rootCausePartUid,
    })
      .then((resp) => {
        const result = resp.result;
        if (result?.method === "start_repair_workflow" && result.started !== true) {
          console.warn("[diagnosis] repair workflow did not start:", result);
          setStarting(false);
          setAwaitingReplan(false);
        }
      })
      .catch((err) => {
        console.warn("[diagnosis] start repair failed:", err);
        setStarting(false);
        setAwaitingReplan(false);
      });
  };

  const handleMoreInfo = () => {
    sendBridge("user_message", {
      text: `I need more information about the diagnosis: ${diagnosis.summary}`,
      session_id: sessionId,
    }).catch(() => {});
    onRequestAssistantOpen?.();
  };

  // ── Card border accent ────────────────────────────────────────
  const borderClass =
    status === "resolved" ? "border-l-2 border-l-brand-lime border-brand-border"
    : status === "rejected" ? "border-brand-border"
    : "border-brand-border";

  return (
    <div
      className={`enterprise-card diagnosis-card rounded-xl border p-4 transition-opacity ${borderClass}`}
      style={{ backgroundColor: surfaceTokens.raised }}
    >
      {/* Title row */}
      <div className="flex items-start justify-between gap-2">
        <h3 className="line-clamp-2 min-w-0 text-sm font-semibold leading-snug text-brand-text">
          {diagnosis.summary}
        </h3>
        <div className="flex shrink-0 flex-wrap justify-end gap-1.5">
          <span
            className="inline-flex items-center gap-1.5 rounded-full border px-2 py-1 text-[10px] font-bold uppercase"
            style={{
              backgroundColor: `${severity.color}1F`,
              borderColor: `${severity.color}99`,
              color: severity.color,
            }}
          >
            <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: severity.color }} />
            {severity.label}
          </span>
          {status === "in_repair" && (
            <span className="inline-flex items-center rounded border border-brand-accent/50 bg-[#001a1a] px-1.5 py-0.5 text-[10px] font-semibold text-brand-accent">
              In Repair
            </span>
          )}
        </div>
      </div>

      {/* Confidence bar */}
      <ConfidenceBar value={diagnosis.confidence} />

      {/* Safety warning */}
      {diagnosis.safetyCritical && (
        <div className="mt-2 flex items-center gap-1.5 rounded-lg bg-[#041218] px-2.5 py-1.5 text-[11px] text-brand-critical">
          <svg className="h-3.5 w-3.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
          </svg>
          Safety-critical — confirm before proceeding
        </div>
      )}

      {/* Evidence */}
      {diagnosis.evidence.length > 0 && (
        <div className="mt-3">
          <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-wide text-brand-muted">Evidence</p>
          <div className="flex flex-wrap gap-1.5">
            {visibleEvidence.items.map((e, i) => (
              <EvidenceChip key={`${e}-${i}`} evidence={diagnosisEvidenceView(e)} />
            ))}
            {visibleEvidence.hiddenCount > 0 && (
              <button
                type="button"
                onClick={() => setEvidenceExpanded(true)}
                className="rounded-full px-1.5 py-1 text-[11px] font-medium text-brand-accent transition-colors hover:text-brand-accent/80"
              >
                + {visibleEvidence.hiddenCount} more
              </button>
            )}
          </div>
        </div>
      )}

      {/* Affected part chips */}
      <PartChips diagnosis={diagnosis} />

      {/* Recommended action */}
      {diagnosis.recommendedAction && (
        <div className="diagnosis-separator mt-3 border-t border-brand-border pt-3">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-brand-muted">Recommended action</p>
          <p className="mt-1 text-xs font-normal leading-relaxed text-brand-text">{diagnosis.recommendedAction}</p>
        </div>
      )}

      {/* Status-specific bottom section */}
      {status === "in_repair" && <InRepairOverlay />}
      {status === "resolved" && <ResolvedOverlay />}
      {status === "rejected" && (
        <RejectedAlternatives
          diagnosis={diagnosis}
          onStartRepair={(uid) => handleStartRepair(uid)}
          onRequestAssistantOpen={onRequestAssistantOpen}
        />
      )}

      {/* Action buttons — only shown when active */}
      {status === "active" && (
        <div className="mt-3.5 space-y-2">
          <button
            onClick={() => handleStartRepair()}
            disabled={starting}
            className="btn-primary w-full px-3 py-2.5 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-60"
          >
            {starting ? (
              <span className="flex items-center justify-center gap-2">
                <svg className="h-4 w-4 animate-spin" viewBox="0 0 24 24" fill="none">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z" />
                </svg>
                Generating Repair Plan…
              </span>
            ) : (
              "Start Repair"
            )}
          </button>
          <div className="flex justify-end gap-3">
            <button
              onClick={onDisagree}
              className="px-1 py-1 text-xs font-medium text-brand-muted transition-colors hover:text-brand-text"
            >
              I disagree
            </button>
            <button
              onClick={handleMoreInfo}
              className="px-1 py-1 text-xs font-medium text-brand-muted transition-colors hover:text-brand-text"
            >
              More info
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

// ── DiagnosisPanel ──────────────────────────────────────────────────────────

export function DiagnosisPanel({
  showHeader = true,
  onDiagnosisContext,
  onRequestAssistantOpen,
}: {
  showHeader?: boolean;
  onDiagnosisContext?: (diagnosis: Diagnosis) => void;
  onRequestAssistantOpen?: () => void;
}) {
  const diagnoses = useSessionStore((s) => s.diagnoses);
  const setDiagnoses = useSessionStore((s) => s.setDiagnoses);
  const [disagreeId, setDisagreeId] = useState<string | null>(null);

  const disagreeingDiagnosis = diagnoses.find((d) => d.id === disagreeId) ?? null;

  return (
    <>
      <div className="diagnosis-panel-shell flex h-full min-h-0 flex-col bg-brand-black">
        {showHeader && (
          <div className="flex items-center justify-between border-b border-brand-border px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="ui-title text-sm font-semibold text-brand-text">Diagnoses</span>
              <span className="rounded-full bg-brand-accent/20 px-1.5 py-0.5 text-[10px] font-bold text-brand-accent">
                {diagnoses.length}
              </span>
            </div>
            {diagnoses.length > 0 && (
              <button
                onClick={() => setDiagnoses([])}
                className="btn-enterprise px-2 py-1 text-xs"
              >
                Clear
              </button>
            )}
          </div>
        )}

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
                <div
                  key={d.id}
                  onClick={(event) => {
                    if ((event.target as HTMLElement).closest("button")) return;
                    onDiagnosisContext?.(d);
                  }}
                  className={onDiagnosisContext ? "cursor-pointer" : undefined}
                >
                  <DiagnosisCard
                    diagnosis={d}
                    onDisagree={() => setDisagreeId(d.id)}
                    onRequestAssistantOpen={onRequestAssistantOpen}
                  />
                </div>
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
