"use client";

import { useState } from "react";
import { useSessionStore, type DetectedDTC, type DtcSeverity } from "@/store/sessionStore";
import { useSceneStore, type HighlightSeverity } from "@/store/sceneStore";

// ── Severity helpers ────────────────────────────────────────────────────────

const SEVERITY_LABEL: Record<DtcSeverity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};

const SEVERITY_CLASSES: Record<DtcSeverity, string> = {
  critical: "bg-red-900/60 text-red-300 border-red-700/40",
  high:     "bg-orange-900/60 text-orange-300 border-orange-700/40",
  medium:   "bg-yellow-900/60 text-yellow-300 border-yellow-700/40",
  low:      "bg-blue-900/60 text-blue-300 border-blue-700/40",
};

const SEVERITY_DOT: Record<DtcSeverity, string> = {
  critical: "bg-red-400",
  high:     "bg-orange-400",
  medium:   "bg-yellow-400",
  low:      "bg-blue-400",
};

// Map DTC severity → 3D highlight severity
const SEVERITY_TO_HIGHLIGHT: Record<DtcSeverity, HighlightSeverity> = {
  critical: "critical",
  high:     "critical",
  medium:   "warning",
  low:      "info",
};

const STATUS_LABEL: Record<string, string> = {
  stored:    "Stored",
  pending:   "Pending",
  permanent: "Permanent",
};

// ── Count badge ─────────────────────────────────────────────────────────────

function CountBadge({ count }: { count: number }) {
  if (count === 0) return null;
  return (
    <span className="ml-1.5 rounded-full bg-red-700/70 px-1.5 py-0.5 text-[10px] font-bold text-red-200">
      {count}
    </span>
  );
}

// ── Single DTC row ──────────────────────────────────────────────────────────

function DtcRow({ dtc, isSelected, onSelect }: {
  dtc: DetectedDTC;
  isSelected: boolean;
  onSelect: () => void;
}) {
  const affectedPartUids = Array.isArray(dtc.affectedPartUids) ? dtc.affectedPartUids : [];

  return (
    <button
      onClick={onSelect}
      className={`w-full rounded-lg border px-3 py-2.5 text-left transition-colors ${
        isSelected
          ? "border-blue-600/50 bg-blue-900/20"
          : "border-neutral-800 bg-neutral-900/60 hover:border-neutral-700 hover:bg-neutral-800/60"
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        {/* Code + description */}
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-mono text-base font-bold text-neutral-100">
              {dtc.code}
            </span>
            <span className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold ${SEVERITY_CLASSES[dtc.severity]}`}>
              {SEVERITY_LABEL[dtc.severity]}
            </span>
          </div>
          <p className="mt-0.5 truncate text-xs text-neutral-400">{dtc.description}</p>
        </div>

        {/* Status pill */}
        <span className="mt-0.5 shrink-0 rounded bg-neutral-800 px-1.5 py-0.5 text-[10px] text-neutral-500">
          {STATUS_LABEL[dtc.status] ?? dtc.status}
        </span>
      </div>

      {/* Affected parts count hint */}
      {affectedPartUids.length > 0 && (
        <p className="mt-1 text-[10px] text-neutral-600">
          {affectedPartUids.length} part{affectedPartUids.length !== 1 ? "s" : ""} affected
          {isSelected ? " — highlighted in 3D" : ""}
        </p>
      )}
    </button>
  );
}

// ── DTCPanel ────────────────────────────────────────────────────────────────

export function DTCPanel() {
  const dtcs = useSessionStore((s) => s.dtcs);
  const [expanded, setExpanded] = useState(true);
  const [selectedCode, setSelectedCode] = useState<string | null>(null);

  const highlightParts = useSceneStore((s) => s.highlightParts);
  const clearHighlights = useSceneStore((s) => s.clearHighlights);
  const focusPart = useSceneStore((s) => s.focusPart);

  const handleSelect = (dtc: DetectedDTC) => {
    if (selectedCode === dtc.code) {
      // Deselect — clear highlights
      setSelectedCode(null);
      clearHighlights();
      return;
    }
    setSelectedCode(dtc.code);

    const affectedPartUids = Array.isArray(dtc.affectedPartUids) ? dtc.affectedPartUids : [];
    if (affectedPartUids.length > 0) {
      highlightParts(affectedPartUids, SEVERITY_TO_HIGHLIGHT[dtc.severity]);
      focusPart(affectedPartUids[0], 1.2);
    }
  };

  return (
    <div className="w-72 rounded-xl border border-neutral-800 bg-neutral-950/90 shadow-2xl backdrop-blur-sm">
      {/* Header */}
      <button
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between rounded-xl px-3 py-2.5 transition-colors hover:bg-neutral-800/40"
      >
        <div className="flex items-center gap-2">
          {/* Severity dots for quick overview */}
          {dtcs.length > 0 && (
            <div className="flex items-center gap-1">
              {(["critical", "high", "medium", "low"] as DtcSeverity[])
                .filter((s) => dtcs.some((d) => d.severity === s))
                .map((s) => (
                  <span key={s} className={`h-2 w-2 rounded-full ${SEVERITY_DOT[s]}`} />
                ))}
            </div>
          )}
          <span className="text-sm font-semibold text-neutral-100">Fault Codes</span>
          <CountBadge count={dtcs.length} />
        </div>
        <svg
          className={`h-4 w-4 text-neutral-500 transition-transform ${expanded ? "rotate-180" : ""}`}
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
          strokeWidth={2}
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
        </svg>
      </button>

      {/* Body */}
      {expanded && (
        <div className="border-t border-neutral-800 px-2 pb-2 pt-1.5">
          {dtcs.length === 0 ? (
            <div className="py-4 text-center">
              <p className="text-xs text-neutral-500">
                No scan performed yet.
              </p>
              <p className="mt-0.5 text-[11px] text-neutral-600">
                Click <span className="font-medium text-neutral-400">Scan Vehicle</span> to start.
              </p>
            </div>
          ) : (
            <div className="flex flex-col gap-1.5 max-h-[60vh] overflow-y-auto pr-0.5 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-neutral-800">
              {dtcs.map((dtc) => (
                <DtcRow
                  key={dtc.code}
                  dtc={dtc}
                  isSelected={selectedCode === dtc.code}
                  onSelect={() => handleSelect(dtc)}
                />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
