"use client";

import { useEffect, useMemo, useState } from "react";
import { useSessionStore } from "@/store/sessionStore";

function formatTime(ts: number): string {
  const d = new Date(ts);
  return d.toLocaleTimeString([], { hour12: false, minute: "2-digit", second: "2-digit" });
}

export function LiveLogDrawer() {
  const liveLog = useSessionStore((s) => s.liveLog);
  const liveLogPeekNonce = useSessionStore((s) => s.liveLogPeekNonce);
  const uxPhase = useSessionStore((s) => s.uxPhase);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (liveLogPeekNonce > 0) setOpen(true);
  }, [liveLogPeekNonce]);

  const rows = useMemo(() => [...liveLog].reverse().slice(0, 120), [liveLog]);
  const hideInPreConnect = uxPhase === "boot" || uxPhase === "vehicle_connection";

  if (hideInPreConnect) return null;

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-0 z-[52]">
      <div className="mx-auto max-w-[1800px] px-4 pb-2">
        <div className="pointer-events-auto ml-auto w-fit">
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            className="btn-enterprise flex items-center gap-2 px-3 py-1.5 text-[11px]"
            aria-expanded={open}
            aria-controls="autodiag-live-log"
          >
            <span className="ui-label text-[10px]">Live Log</span>
            <span className="text-brand-text">{liveLog.length}</span>
            <span className="text-brand-muted">{open ? "Hide" : "Show"}</span>
          </button>
        </div>

        {open && (
          <div
            id="autodiag-live-log"
            className="enterprise-surface mt-2 max-h-56 overflow-y-auto rounded-sm bg-brand-black/90 p-2"
          >
            {rows.length === 0 ? (
              <p className="px-2 py-3 text-xs text-brand-muted">No live events yet.</p>
            ) : (
              <div className="space-y-1">
                {rows.map((entry) => (
                  <div
                    key={entry.id}
                    className="grid grid-cols-[64px_64px_minmax(0,1fr)] items-start gap-2 rounded-sm border border-brand-border/50 bg-brand-surface/30 px-2 py-1"
                  >
                    <span className="font-mono text-[10px] text-brand-muted">
                      {formatTime(entry.ts)}
                    </span>
                    <span className="ui-label text-[9px]">{entry.scope}</span>
                    <span className="truncate text-[11px] text-brand-text">{entry.message}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
