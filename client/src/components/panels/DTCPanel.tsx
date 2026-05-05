"use client";

import { useCallback, useEffect, useState } from "react";
import { useSessionStore, type DetectedDTC, type DtcSeverity } from "@/store/sessionStore";
import { useSceneStore, type HighlightSeverity } from "@/store/sceneStore";
import { statusTokens, surfaceTokens } from "@/styles/tokens";
import {
  dtcSeverityTone,
  dtcTriageBreakdownLabel,
  sortDtcsForTriage,
  type DtcSeverityTone,
} from "./dtcTriageTable";

// ── Severity helpers ────────────────────────────────────────────────────────

const SEVERITY_LABEL: Record<DtcSeverity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};

const SEVERITY_CLASSES: Record<DtcSeverity, string> = {
  critical: "bg-[#1a0000] text-brand-critical border-brand-critical/60",
  high: "bg-[#1a0800] text-brand-warning border-brand-warning/60",
  medium: "bg-[#1a1400] text-brand-gold border-brand-gold/60",
  low: "bg-[#001a1a] text-brand-accent border-brand-accent/40",
};

// Map DTC severity → 3D highlight severity
const SEVERITY_TO_HIGHLIGHT: Record<DtcSeverity, HighlightSeverity> = {
  critical: "critical",
  high: "critical",
  medium: "warning",
  low: "info",
};

const STATUS_LABEL: Record<string, string> = {
  stored: "Stored",
  pending: "Pending",
  permanent: "Permanent",
};

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8765";
const SHOW_SIMULATOR_MENU = process.env.NODE_ENV === "development";

interface SimulatorPresetSelection {
  code: string;
  statuses: Array<"stored" | "pending">;
}

interface SimulatorPreset {
  id: string;
  label: string;
  description: string;
  confidence_hint: string;
  selection: SimulatorPresetSelection[];
}

interface SimulatorCatalogResponse {
  simulator: boolean;
  presets: SimulatorPreset[];
  active_preset_id: string | null;
}

function normalizePreset(raw: unknown): SimulatorPreset | null {
  if (!raw || typeof raw !== "object") return null;
  const src = raw as Record<string, unknown>;
  const id = String(src.id ?? "").trim();
  if (!id) return null;

  const selection: SimulatorPresetSelection[] = [];
  if (Array.isArray(src.selection)) {
    for (const rawItem of src.selection) {
      if (!rawItem || typeof rawItem !== "object") continue;
      const item = rawItem as Record<string, unknown>;
      const code = String(item.code ?? "").trim().toUpperCase();
      if (!code) continue;
      const statuses = Array.isArray(item.statuses)
        ? item.statuses
            .filter((v): v is string => typeof v === "string")
            .map((v) => v.toLowerCase())
            .filter((v): v is "stored" | "pending" => v === "stored" || v === "pending")
        : [];
      if (statuses.length > 0) {
        selection.push({ code, statuses });
      }
    }
  }

  return {
    id,
    label: String(src.label ?? id),
    description: String(src.description ?? ""),
    confidence_hint: String(src.confidence_hint ?? ""),
    selection,
  };
}

// ── Count badge ─────────────────────────────────────────────────────────────

function CountBadge({ count }: { count: number }) {
  if (count === 0) return null;
  return (
    <span className="rounded-full bg-brand-critical/20 px-1.5 py-0.5 text-[10px] font-bold text-brand-critical">
      {count}
    </span>
  );
}

function edgeColorFor(tone: DtcSeverityTone): string {
  if (tone === "critical") return statusTokens.critical;
  if (tone === "warning") return statusTokens.warning;
  if (tone === "info") return statusTokens.info;
  return "#606060";
}

// ── Single DTC row ──────────────────────────────────────────────────────────

function DtcRow({
  dtc,
  isSelected,
  isInRepair,
  onSelect,
}: {
  dtc: DetectedDTC;
  isSelected: boolean;
  isInRepair: boolean;
  onSelect: () => void;
}) {
  const isActive = isSelected || isInRepair;
  const tone = dtcSeverityTone(dtc);

  return (
    <button
      onClick={onSelect}
      className={`group relative grid w-full grid-cols-[3px_minmax(0,1fr)] items-stretch text-left transition-colors ${
        isActive ? "bg-[#1A2027] hover:bg-[#222A33]" : "hover:bg-white/[0.035]"
      }`}
    >
      <span aria-hidden="true" className="block" style={{ backgroundColor: edgeColorFor(tone) }} />
      <div className="grid min-w-0 grid-cols-[auto_auto_minmax(0,1fr)_auto] items-center gap-2 px-3 py-2.5">
        <span className="font-mono text-[13px] font-semibold text-brand-text">{dtc.code}</span>
        <span
          className={`inline-flex shrink-0 items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
            SEVERITY_CLASSES[dtc.severity]
          }`}
        >
          {SEVERITY_LABEL[dtc.severity]}
        </span>
        <span className="min-w-0 truncate text-xs text-brand-muted">{dtc.description}</span>
        <div className="flex shrink-0 items-center gap-2 text-right">
          {isInRepair && (
            <span className="text-[10px] font-medium" style={{ color: statusTokens.ok }}>
              ● In Repair
            </span>
          )}
          <span className="text-[10px] text-brand-muted">
            {STATUS_LABEL[dtc.status] ?? dtc.status}
          </span>
        </div>
      </div>
    </button>
  );
}

function dtcCodeFromEvidence(evidence: string[] | undefined): string | null {
  return evidence?.[0]?.match(/^([A-Z]\d{4})/)?.[1] ?? null;
}

// ── DTCPanel ────────────────────────────────────────────────────────────────

export function DTCPanel() {
  const dtcs = useSessionStore((s) => s.dtcs);
  const diagnoses = useSessionStore((s) => s.diagnoses);
  const isWorkflowActive = useSessionStore((s) => s.isWorkflowActive);
  const workflowDiagnosisId = useSessionStore((s) => s.workflowDiagnosisId);
  const [expanded, setExpanded] = useState(true);
  const [selectedCode, setSelectedCode] = useState<string | null>(null);

  const [menuExpanded, setMenuExpanded] = useState(true);
  const [presets, setPresets] = useState<SimulatorPreset[]>([]);
  const [activePresetId, setActivePresetId] = useState<string | null>(null);
  const [menuLoading, setMenuLoading] = useState(false);
  const [menuSaving, setMenuSaving] = useState(false);
  const [menuError, setMenuError] = useState<string | null>(null);

  const highlightParts = useSceneStore((s) => s.highlightParts);
  const clearHighlights = useSceneStore((s) => s.clearHighlights);
  const focusPart = useSceneStore((s) => s.focusPart);

  const triageRows = sortDtcsForTriage(dtcs);
  const breakdownLabel = dtcTriageBreakdownLabel(dtcs);
  const inRepairDtcCode = isWorkflowActive
    ? dtcCodeFromEvidence(
        diagnoses.find((d) => d.id === (workflowDiagnosisId ?? diagnoses[0]?.id))?.evidence,
      )
    : null;

  const applyCatalogPayload = useCallback((payload: unknown) => {
    if (!payload || typeof payload !== "object") return;
    const src = payload as Partial<SimulatorCatalogResponse>;
    if (!Array.isArray(src.presets)) return;
    const normalized = src.presets.map(normalizePreset).filter((row): row is SimulatorPreset => row !== null);
    setPresets(normalized);
    setActivePresetId(typeof src.active_preset_id === "string" ? src.active_preset_id : null);
  }, []);

  const loadCatalog = useCallback(async () => {
    if (!SHOW_SIMULATOR_MENU) return;
    setMenuLoading(true);
    setMenuError(null);
    try {
      const resp = await fetch(`${API_BASE_URL}/debug/dtc_catalog`, { method: "GET" });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = (await resp.json()) as SimulatorCatalogResponse;
      applyCatalogPayload(data);
    } catch (err) {
      setMenuError(`Failed to load simulator DTC menu (${String(err)})`);
    } finally {
      setMenuLoading(false);
    }
  }, [applyCatalogPayload]);

  useEffect(() => {
    if (!SHOW_SIMULATOR_MENU) return;
    void loadCatalog();
  }, [loadCatalog]);

  const applyPreset = async (preset: SimulatorPreset) => {
    setMenuSaving(true);
    setMenuError(null);
    try {
      const resp = await fetch(`${API_BASE_URL}/debug/dtc_selection`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ selection: preset.selection }),
      });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = (await resp.json()) as SimulatorCatalogResponse;
      applyCatalogPayload(data);
    } catch (err) {
      setMenuError(`Failed to apply DTC selection (${String(err)})`);
    } finally {
      setMenuSaving(false);
    }
  };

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
    <div
      className="w-72 rounded-xl border shadow-2xl backdrop-blur-sm"
      style={{
        backgroundColor: surfaceTokens.raised,
        borderColor: surfaceTokens.elevated,
      }}
    >
      {/* Header */}
      <button
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between rounded-xl px-3 py-2.5 transition-colors hover:bg-brand-surface/40"
      >
        <div className="flex items-center gap-2">
          <div className="text-left">
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold text-brand-text">Fault Codes</span>
              <CountBadge count={dtcs.length} />
            </div>
            {dtcs.length > 0 && (
              <div className="mt-0.5 text-[10px] font-medium text-brand-muted">{breakdownLabel}</div>
            )}
          </div>
        </div>
        <svg
          className={`h-4 w-4 text-brand-muted transition-transform ${expanded ? "rotate-180" : ""}`}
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
        <div className="border-t border-brand-border px-2 pb-2 pt-1.5">
          {SHOW_SIMULATOR_MENU && (
            <div className="mb-2 rounded-lg border border-brand-border bg-brand-surface/60">
              <button
                onClick={() => setMenuExpanded((v) => !v)}
                className="flex w-full items-center justify-between px-2.5 py-2 text-left"
              >
                <span className="text-[11px] font-semibold tracking-wide text-brand-accent">
                  Simulator DTC Menu
                </span>
                <span className="text-[10px] text-brand-muted">{menuExpanded ? "Hide" : "Show"}</span>
              </button>

              {menuExpanded && (
                <div className="border-t border-brand-border px-2.5 pb-2.5 pt-2">
                  <div className="max-h-64 space-y-1.5 overflow-y-auto pr-0.5 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-brand-border">
                    {menuLoading ? (
                      <p className="text-[11px] text-brand-muted">Loading catalogue…</p>
                    ) : presets.length === 0 ? (
                      <p className="text-[11px] text-brand-muted">No simulator presets available.</p>
                    ) : (
                      presets.map((preset) => {
                        const isActive = activePresetId === preset.id;
                        return (
                          <button
                            key={preset.id}
                            onClick={() => void applyPreset(preset)}
                            disabled={menuLoading || menuSaving}
                            className={`w-full rounded border px-2 py-2 text-left transition-colors disabled:opacity-50 ${
                              isActive
                                ? "border-brand-accent/60 bg-[#001a1a]"
                                : "border-brand-border bg-brand-black/60 hover:border-brand-border/60 hover:bg-brand-surface"
                            }`}
                          >
                            <div className="flex items-start justify-between gap-2">
                              <div className="min-w-0">
                                <div className="text-[11px] font-semibold text-brand-text">
                                  {preset.label}
                                </div>
                                <p className="mt-0.5 line-clamp-2 text-[10px] text-brand-muted">
                                  {preset.description}
                                </p>
                              </div>
                              <span
                                className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] ${
                                  isActive
                                    ? "bg-brand-accent/20 text-brand-accent"
                                    : "bg-brand-surface text-brand-muted"
                                }`}
                              >
                                {isActive ? "Active" : "Apply"}
                              </span>
                            </div>
                            <div className="mt-1.5 flex flex-wrap gap-1">
                              {preset.selection.map((item) => (
                                <span
                                  key={item.code}
                                  className="rounded bg-brand-surface/80 px-1.5 py-0.5 font-mono text-[10px] text-brand-text"
                                >
                                  {item.code}
                                  <span className="font-sans text-brand-muted">
                                    {" "}
                                    {item.statuses.join("/")}
                                  </span>
                                </span>
                              ))}
                            </div>
                            {preset.confidence_hint && (
                              <p className="mt-1.5 text-[10px] text-brand-accent/80">
                                {preset.confidence_hint}
                              </p>
                            )}
                          </button>
                        );
                      })
                    )}
                  </div>

                  {menuError && <p className="mt-2 text-[10px] text-brand-critical">{menuError}</p>}
                </div>
              )}
            </div>
          )}

          {dtcs.length === 0 ? (
            <div className="py-4 text-center">
              <p className="text-xs text-brand-muted">No scan performed yet.</p>
              <p className="mt-0.5 text-[11px] text-brand-muted/70">
                Click <span className="font-medium text-brand-text">Scan Vehicle</span> to start.
              </p>
            </div>
          ) : (
            <div className="max-h-[60vh] overflow-y-auto pr-0.5 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-brand-border">
              <div className="divide-y divide-brand-border overflow-hidden rounded-b-lg border-y border-brand-border">
                {triageRows.map((dtc) => (
                  <DtcRow
                    key={dtc.code}
                    dtc={dtc}
                    isSelected={selectedCode === dtc.code}
                    isInRepair={inRepairDtcCode === dtc.code}
                    onSelect={() => handleSelect(dtc)}
                  />
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
