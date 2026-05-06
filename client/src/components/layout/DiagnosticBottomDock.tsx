"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useSessionStore, type Diagnosis } from "@/store/sessionStore";
import { surfaceTokens } from "@/styles/tokens";

/** Soft target for the sliding progress bar (actual scans vary). */
const SCAN_TARGET_MS = 55_000;

function formatElapsed(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${r.toString().padStart(2, "0")}`;
}

function HypothesisCard({ d, rank }: { d: Diagnosis; rank: number }) {
  const pct = Math.round((d.confidence ?? 0) * 100);
  const uids = d.affectedPartUids ?? (d.rootCausePartUid ? [d.rootCausePartUid] : []);
  const ev = d.evidence?.slice(0, 3) ?? [];

  return (
    <div
      className="min-w-[200px] max-w-[280px] shrink-0 rounded-sm border border-brand-border/70 bg-brand-black/55 p-2.5"
      style={{ borderColor: surfaceTokens.elevated }}
    >
      <div className="ui-label text-[9px] text-brand-muted">Hypothesis {rank}</div>
      <p className="mt-0.5 line-clamp-2 text-[11px] font-semibold text-brand-text">{d.summary}</p>
      <div className="mt-1 flex items-center justify-between gap-2">
        <span className="text-[10px] text-brand-muted">Confidence</span>
        <span className="font-mono text-xs font-bold text-brand-accent">{pct}%</span>
      </div>
      {ev.length > 0 && (
        <ul className="mt-1.5 space-y-0.5 border-t border-brand-border/40 pt-1.5">
          {ev.map((line) => (
            <li key={line} className="line-clamp-2 font-mono text-[10px] text-brand-muted">
              {line}
            </li>
          ))}
        </ul>
      )}
      {uids.length > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-1">
          {uids.slice(0, 4).map((uid) => (
            <span key={uid} className="rounded bg-brand-surface/80 px-1 py-0.5 font-mono text-[9px] text-brand-text">
              {uid.includes(".") ? uid.split(".").pop() : uid}
            </span>
          ))}
          {uids.length > 4 && (
            <span className="text-[9px] text-brand-muted">+{uids.length - 4}</span>
          )}
        </div>
      )}
    </div>
  );
}

export function DiagnosticBottomDock() {
  const uxPhase = useSessionStore((s) => s.uxPhase);
  const scanProgress = useSessionStore((s) => s.scanProgress);
  const liveLog = useSessionStore((s) => s.liveLog);
  const diagnoses = useSessionStore((s) => s.diagnoses);
  const hasScanRun = useSessionStore((s) => s.hasScanRun);
  const peekLiveLog = useSessionStore((s) => s.peekLiveLog);
  const enterDiagnosisReview = useSessionStore((s) => s.enterDiagnosisReview);
  const requestConfirmation = useSessionStore((s) => s.requestConfirmation);

  const [scanStartedAt, setScanStartedAt] = useState<number | null>(null);
  const prevScan = useRef<string | null>(null);

  useEffect(() => {
    if (scanProgress && prevScan.current === null) setScanStartedAt(Date.now());
    if (!scanProgress) setScanStartedAt(null);
    prevScan.current = scanProgress;
  }, [scanProgress]);

  const [, setElapsedTick] = useState(0);
  useEffect(() => {
    if (!scanProgress || !scanStartedAt) return;
    const id = window.setInterval(() => setElapsedTick((x) => x + 1), 400);
    return () => window.clearInterval(id);
  }, [scanProgress, scanStartedAt]);

  const elapsedMs = scanStartedAt ? Date.now() - scanStartedAt : 0;
  const scanBarPct = Math.min(100, Math.round((elapsedMs / SCAN_TARGET_MS) * 100));

  const scanTail = useMemo(() => {
    return liveLog
      .filter((e) => e.scope === "scan" || e.scope === "system")
      .slice(-6)
      .reverse();
  }, [liveLog]);

  const showScanDock = uxPhase === "active_scan" && Boolean(scanProgress);
  const showAnalysisDock =
    uxPhase === "ai_analysis" && hasScanRun && !scanProgress && !requestConfirmation;

  if (showScanDock) {
    return (
      <div className="pointer-events-none fixed inset-x-0 bottom-11 z-[41] flex justify-center px-4 pb-1">
        <div
          className="animate-autodiag-dock enterprise-surface pointer-events-auto flex w-full max-w-[1400px] flex-col gap-2 rounded-sm border border-brand-border/60 bg-brand-black/94 px-4 py-2.5 shadow-xl backdrop-blur-md"
          style={{ borderColor: surfaceTokens.elevated }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="ui-title text-[11px] text-brand-text">Active scan</span>
              <span className="h-2 w-2 animate-pulse rounded-full bg-brand-accent shadow-[0_0_10px_rgba(0,229,255,0.6)]" />
              <span className="max-w-[min(520px,48vw)] truncate font-mono text-[11px] text-brand-muted">
                {scanProgress}
              </span>
            </div>
            <div className="flex items-center gap-3 font-mono text-[11px] text-brand-muted">
              <span>
                Elapsed <span className="text-brand-text">{formatElapsed(elapsedMs)}</span>
              </span>
              <button type="button" onClick={() => peekLiveLog()} className="btn-enterprise px-2 py-1 text-[10px]">
                Live log
              </button>
            </div>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-brand-border/40">
            <div
              className="h-full bg-gradient-to-r from-brand-accent/80 to-brand-accent transition-[width] duration-300 ease-out"
              style={{ width: `${Math.max(8, scanBarPct)}%` }}
            />
          </div>
          <div className="max-h-[72px] space-y-0.5 overflow-y-auto rounded-sm border border-brand-border/50 bg-brand-surface/25 px-2 py-1">
            {scanTail.length === 0 ? (
              <p className="font-mono text-[10px] text-brand-muted">Awaiting ECU / DTC log lines…</p>
            ) : (
              scanTail.map((row) => (
                <p key={row.id} className="font-mono text-[10px] text-brand-muted">
                  <span className="text-brand-accent/90">{row.scope}</span> · {row.message}
                </p>
              ))
            )}
          </div>
        </div>
      </div>
    );
  }

  if (showAnalysisDock) {
    const canReview = diagnoses.length > 0;

    return (
      <div className="pointer-events-none fixed inset-x-0 bottom-11 z-[41] flex max-h-[min(46vh,420px)] justify-center px-4 pb-1">
        <div
          className="animate-autodiag-dock enterprise-surface pointer-events-auto flex max-h-full w-full max-w-[1400px] flex-col rounded-sm border border-brand-accent/35 bg-brand-black/95 shadow-2xl backdrop-blur-md"
          style={{ borderColor: surfaceTokens.elevated }}
        >
          <div className="flex shrink-0 items-center justify-between gap-3 border-b border-brand-border/50 px-4 py-2">
            <div>
              <h2 className="ui-title text-xs text-brand-text">AI diagnostic analysis</h2>
              <p className="text-[10px] text-brand-muted">
                Hypothesis cards below replace the scan dock. Agent reasoning streams in the assistant rail →
              </p>
            </div>
            <button
              type="button"
              disabled={!canReview}
              onClick={() => enterDiagnosisReview()}
              className="btn-primary shrink-0 px-4 py-2 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-45"
            >
              Review diagnosis
            </button>
          </div>
          <div className="max-h-[min(280px,38vh)] min-h-0 overflow-y-auto px-4 py-3">
            <div className="flex flex-wrap gap-3 pb-1">
              {diagnoses.length === 0 ? (
                <div className="rounded-sm border border-dashed border-brand-border/60 px-4 py-8 text-center">
                  <p className="text-[11px] text-brand-muted">
                    Streaming hypotheses… cards populate when the agent attaches structured diagnoses.
                  </p>
                </div>
              ) : (
                diagnoses.map((d, i) => <HypothesisCard key={d.id} d={d} rank={i + 1} />)
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }

  return null;
}
