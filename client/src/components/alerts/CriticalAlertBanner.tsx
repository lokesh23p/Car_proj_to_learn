"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useTelemetryStore, type CriticalSensorAlert } from "@/store/telemetryStore";
import {
  criticalAlertRecommendation,
  criticalAlertText,
  visibleCriticalAlerts,
  type CriticalAlertView,
} from "./criticalAlertMetrics";

const RESOLVE_GRACE_MS = 3000;
const DISMISSED_STORAGE_KEY = "avds:dismissed_alert_ids";

function loadDismissedIds(): Set<string> {
  try {
    const raw = localStorage.getItem(DISMISSED_STORAGE_KEY);
    if (!raw) return new Set();
    return new Set(JSON.parse(raw) as string[]);
  } catch {
    return new Set();
  }
}

function saveDismissedIds(ids: Set<string>): void {
  try {
    localStorage.setItem(DISMISSED_STORAGE_KEY, JSON.stringify([...ids]));
  } catch {
    // storage full or unavailable — silent no-op
  }
}

function toAlertView(alert: CriticalSensorAlert): CriticalAlertView {
  return {
    id: alert.id,
    pid: alert.pid,
    sensorName: alert.sensorName,
    value: alert.value,
    unit: alert.unit,
    limit: alert.limit,
    band: alert.band,
    timestamp: alert.timestamp,
  };
}

function WarningTriangleIcon() {
  return (
    <svg className="h-5 w-5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v4m0 4h.01M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
    </svg>
  );
}

export function CriticalAlertBanner() {
  const criticalAlerts = useTelemetryStore((s) => s.criticalAlerts);
  const [displayAlerts, setDisplayAlerts] = useState<CriticalAlertView[]>([]);
  const [dismissedIds, setDismissedIds] = useState<Set<string>>(loadDismissedIds);
  const [expanded, setExpanded] = useState(false);
  const removalTimers = useRef<Map<string, number>>(new Map());

  useEffect(() => {
    const active = criticalAlerts.map(toAlertView);
    const activeIds = new Set(active.map((alert) => alert.id));

    setDismissedIds((previous) => {
      const next = new Set(previous);
      for (const id of next) {
        if (!activeIds.has(id)) next.delete(id);
      }
      saveDismissedIds(next);
      return next;
    });

    setDisplayAlerts((previous) => {
      const byId = new Map(previous.map((alert) => [alert.id, alert]));
      for (const alert of active) {
        byId.set(alert.id, alert);
        const timer = removalTimers.current.get(alert.id);
        if (timer !== undefined) {
          window.clearTimeout(timer);
          removalTimers.current.delete(alert.id);
        }
      }

      for (const alert of previous) {
        if (!activeIds.has(alert.id) && !removalTimers.current.has(alert.id)) {
          const timer = window.setTimeout(() => {
            setDisplayAlerts((current) => current.filter((item) => item.id !== alert.id));
            removalTimers.current.delete(alert.id);
          }, RESOLVE_GRACE_MS);
          removalTimers.current.set(alert.id, timer);
        }
      }

      return Array.from(byId.values());
    });
  }, [criticalAlerts]);

  useEffect(() => {
    return () => {
      for (const timer of removalTimers.current.values()) {
        window.clearTimeout(timer);
      }
      removalTimers.current.clear();
    };
  }, []);

  function dismissAlert(id: string) {
    const timer = removalTimers.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      removalTimers.current.delete(id);
    }
    setDisplayAlerts((items) => items.filter((item) => item.id !== id));
    setDismissedIds((ids) => {
      const next = new Set(ids).add(id);
      saveDismissedIds(next);
      return next;
    });
  }

  const { visible, moreCount } = useMemo(
    () => visibleCriticalAlerts(displayAlerts, dismissedIds, expanded),
    [displayAlerts, dismissedIds, expanded],
  );

  if (visible.length === 0 && moreCount === 0) return null;

  return (
    <div className="pointer-events-none fixed inset-x-0 top-12 z-30 animate-critical-alert-slide">
      <div
        className="pointer-events-auto w-full border-y text-[#CFF9FF] shadow-2xl backdrop-blur-sm"
        style={{
          backgroundColor: "#041218F2",
          backgroundImage:
            "linear-gradient(100deg, rgba(0,229,255,0.04) 0%, rgba(0,229,255,0.14) 45%, rgba(0,229,255,0.04) 72%)",
          backgroundSize: "220% 100%",
          animation: "critical-alert-shimmer 2.6s linear infinite",
          borderColor: "rgba(0,229,255,0.4)",
          boxShadow: "0 0 18px rgba(0,229,255,0.22)",
        }}
        role="alert"
        aria-live="assertive"
      >
        <div className="mx-auto flex w-full max-w-[1800px] flex-col">
          {visible.map((alert) => (
            <div
              key={alert.id}
              className="grid min-h-[52px] grid-cols-[auto_minmax(0,1fr)_minmax(220px,0.36fr)_auto] items-center gap-3 border-b px-4 py-2 last:border-b-0"
              style={{ borderColor: "rgba(0,229,255,0.22)" }}
            >
              <WarningTriangleIcon />
              <p className="min-w-0 truncate text-sm font-semibold tracking-wide text-[#E6FDFF]">
                {criticalAlertText(alert)}
              </p>
              <p className="min-w-0 truncate text-right text-xs font-medium text-[#8EDCE8]">
                {criticalAlertRecommendation(alert)}
              </p>
              <button
                type="button"
                onClick={() => dismissAlert(alert.id)}
                className="flex h-8 w-8 items-center justify-center rounded-sm text-[#8EDCE8] transition-colors hover:bg-[#00E5FF1A] hover:text-[#E6FDFF]"
                aria-label={`Dismiss ${alert.sensorName} critical alert`}
                title="Dismiss alert"
              >
                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
                </svg>
              </button>
            </div>
          ))}
          {(moreCount > 0 || expanded) && (
            <div className="flex items-center justify-end gap-3 px-4 pb-2 pt-1">
              {moreCount > 0 && (
                <button
                  type="button"
                  onClick={() => setExpanded(true)}
                  className="text-xs font-semibold text-[#BEEFF5] underline-offset-2 hover:text-[#E6FDFF] hover:underline"
                >
                  and {moreCount} more
                </button>
              )}
              {expanded && (
                <button
                  type="button"
                  onClick={() => setExpanded(false)}
                  className="text-xs font-semibold text-[#8EDCE8] underline-offset-2 hover:text-[#E6FDFF] hover:underline"
                >
                  Show fewer
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
