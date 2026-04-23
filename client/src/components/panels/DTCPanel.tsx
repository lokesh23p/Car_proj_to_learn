"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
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
  high: "bg-orange-900/60 text-orange-300 border-orange-700/40",
  medium: "bg-yellow-900/60 text-yellow-300 border-yellow-700/40",
  low: "bg-blue-900/60 text-blue-300 border-blue-700/40",
};

const SEVERITY_DOT: Record<DtcSeverity, string> = {
  critical: "bg-red-400",
  high: "bg-orange-400",
  medium: "bg-yellow-400",
  low: "bg-blue-400",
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
const SHOW_SIMULATOR_MENU = process.env.NODE_ENV !== "production";

interface SimulatorCatalogEntry {
  code: string;
  description: string;
  severity: DtcSeverity;
  default_status: "stored" | "pending";
  tags: string[];
  active_statuses: Array<"stored" | "pending">;
  is_active: boolean;
}

interface SimulatorCatalogResponse {
  simulator: boolean;
  catalog: SimulatorCatalogEntry[];
}

interface SelectionDraft {
  stored: boolean;
  pending: boolean;
}

function normalizeCatalogEntry(raw: unknown): SimulatorCatalogEntry | null {
  if (!raw || typeof raw !== "object") return null;
  const src = raw as Record<string, unknown>;
  const code = String(src.code ?? "").trim().toUpperCase();
  if (!code) return null;

  const severityRaw = String(src.severity ?? "medium").toLowerCase();
  const severity: DtcSeverity =
    severityRaw === "critical" || severityRaw === "high" || severityRaw === "low"
      ? severityRaw
      : "medium";

  const defaultStatusRaw = String(src.default_status ?? "stored").toLowerCase();
  const defaultStatus: "stored" | "pending" = defaultStatusRaw === "pending" ? "pending" : "stored";

  const activeStatuses = Array.isArray(src.active_statuses)
    ? src.active_statuses
        .filter((v): v is string => typeof v === "string")
        .map((v) => v.toLowerCase())
        .filter((v): v is "stored" | "pending" => v === "stored" || v === "pending")
    : [];

  return {
    code,
    description: String(src.description ?? ""),
    severity,
    default_status: defaultStatus,
    tags: Array.isArray(src.tags)
      ? src.tags.filter((v): v is string => typeof v === "string")
      : [],
    active_statuses: activeStatuses,
    is_active: activeStatuses.length > 0,
  };
}

function buildDraft(catalog: SimulatorCatalogEntry[]): Record<string, SelectionDraft> {
  const out: Record<string, SelectionDraft> = {};
  for (const row of catalog) {
    out[row.code] = {
      stored: row.active_statuses.includes("stored"),
      pending: row.active_statuses.includes("pending"),
    };
  }
  return out;
}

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

function DtcRow({
  dtc,
  isSelected,
  onSelect,
}: {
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
            <span className="font-mono text-base font-bold text-neutral-100">{dtc.code}</span>
            <span
              className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
                SEVERITY_CLASSES[dtc.severity]
              }`}
            >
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

  const [menuExpanded, setMenuExpanded] = useState(true);
  const [catalog, setCatalog] = useState<SimulatorCatalogEntry[]>([]);
  const [draft, setDraft] = useState<Record<string, SelectionDraft>>({});
  const [search, setSearch] = useState("");
  const [menuLoading, setMenuLoading] = useState(false);
  const [menuSaving, setMenuSaving] = useState(false);
  const [menuError, setMenuError] = useState<string | null>(null);

  const highlightParts = useSceneStore((s) => s.highlightParts);
  const clearHighlights = useSceneStore((s) => s.clearHighlights);
  const focusPart = useSceneStore((s) => s.focusPart);

  const applyCatalogPayload = useCallback((payload: unknown) => {
    if (!payload || typeof payload !== "object") return;
    const src = payload as Partial<SimulatorCatalogResponse>;
    if (!Array.isArray(src.catalog)) return;
    const normalized = src.catalog.map(normalizeCatalogEntry).filter((row): row is SimulatorCatalogEntry => row !== null);
    setCatalog(normalized);
    setDraft(buildDraft(normalized));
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

  const filteredCatalog = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return catalog;
    return catalog.filter((row) => {
      return row.code.toLowerCase().includes(q) || row.description.toLowerCase().includes(q);
    });
  }, [catalog, search]);

  const updateDraftStatus = (code: string, status: "stored" | "pending", checked: boolean) => {
    setDraft((prev) => {
      const base = prev[code] ?? { stored: false, pending: false };
      return {
        ...prev,
        [code]: {
          ...base,
          [status]: checked,
        },
      };
    });
  };

  const applySelection = async () => {
    setMenuSaving(true);
    setMenuError(null);
    try {
      const selection = Object.entries(draft)
        .map(([code, state]) => {
          const statuses: Array<"stored" | "pending"> = [];
          if (state.stored) statuses.push("stored");
          if (state.pending) statuses.push("pending");
          return { code, statuses };
        })
        .filter((item) => item.statuses.length > 0);

      const resp = await fetch(`${API_BASE_URL}/debug/dtc_selection`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ selection }),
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
          {SHOW_SIMULATOR_MENU && (
            <div className="mb-2 rounded-lg border border-neutral-800 bg-neutral-900/60">
              <button
                onClick={() => setMenuExpanded((v) => !v)}
                className="flex w-full items-center justify-between px-2.5 py-2 text-left"
              >
                <span className="text-[11px] font-semibold tracking-wide text-cyan-300">
                  Simulator DTC Menu
                </span>
                <span className="text-[10px] text-neutral-500">{menuExpanded ? "Hide" : "Show"}</span>
              </button>

              {menuExpanded && (
                <div className="border-t border-neutral-800 px-2.5 pb-2.5 pt-2">
                  <div className="mb-2 flex gap-1.5">
                    <input
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      placeholder="Search DTC code or text"
                      className="w-full rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-[11px] text-neutral-200 outline-none focus:border-cyan-600/60"
                    />
                    <button
                      onClick={() => void loadCatalog()}
                      disabled={menuLoading || menuSaving}
                      className="rounded-md border border-neutral-700 px-2 py-1 text-[10px] text-neutral-300 hover:bg-neutral-800 disabled:opacity-40"
                    >
                      Refresh
                    </button>
                  </div>

                  <div className="max-h-44 space-y-1 overflow-y-auto pr-0.5 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-neutral-800">
                    {menuLoading ? (
                      <p className="text-[11px] text-neutral-500">Loading catalogue…</p>
                    ) : filteredCatalog.length === 0 ? (
                      <p className="text-[11px] text-neutral-500">No matching DTCs.</p>
                    ) : (
                      filteredCatalog.map((row) => {
                        const state = draft[row.code] ?? {
                          stored: row.active_statuses.includes("stored"),
                          pending: row.active_statuses.includes("pending"),
                        };
                        return (
                          <div key={row.code} className="rounded border border-neutral-800 bg-neutral-950/60 px-2 py-1.5">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-mono text-[11px] font-bold text-neutral-200">{row.code}</span>
                              <span className="text-[10px] text-neutral-500">{SEVERITY_LABEL[row.severity]}</span>
                            </div>
                            <p className="mt-0.5 line-clamp-2 text-[10px] text-neutral-500">{row.description}</p>
                            <div className="mt-1.5 flex items-center gap-3 text-[10px] text-neutral-300">
                              <label className="inline-flex items-center gap-1">
                                <input
                                  type="checkbox"
                                  checked={state.stored}
                                  onChange={(e) => updateDraftStatus(row.code, "stored", e.target.checked)}
                                />
                                Stored
                              </label>
                              <label className="inline-flex items-center gap-1">
                                <input
                                  type="checkbox"
                                  checked={state.pending}
                                  onChange={(e) => updateDraftStatus(row.code, "pending", e.target.checked)}
                                />
                                Pending
                              </label>
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>

                  {menuError && <p className="mt-2 text-[10px] text-red-400">{menuError}</p>}

                  <button
                    onClick={() => void applySelection()}
                    disabled={menuLoading || menuSaving}
                    className="mt-2 w-full rounded-md border border-cyan-700/50 bg-cyan-900/30 px-2 py-1.5 text-[11px] font-semibold text-cyan-200 hover:bg-cyan-900/50 disabled:opacity-40"
                  >
                    {menuSaving ? "Applying…" : "Apply Selection"}
                  </button>
                </div>
              )}
            </div>
          )}

          {dtcs.length === 0 ? (
            <div className="py-4 text-center">
              <p className="text-xs text-neutral-500">No scan performed yet.</p>
              <p className="mt-0.5 text-[11px] text-neutral-600">
                Click <span className="font-medium text-neutral-400">Scan Vehicle</span> to start.
              </p>
            </div>
          ) : (
            <div className="max-h-[60vh] overflow-y-auto pr-0.5 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-neutral-800">
              <div className="mb-1.5 px-1 text-[10px] uppercase tracking-wide text-neutral-500">Scan Results</div>
              <div className="flex flex-col gap-1.5">
                {dtcs.map((dtc) => (
                  <DtcRow
                    key={dtc.code}
                    dtc={dtc}
                    isSelected={selectedCode === dtc.code}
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
