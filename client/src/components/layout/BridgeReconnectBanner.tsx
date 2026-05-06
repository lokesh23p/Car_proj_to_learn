"use client";

import { useSessionStore } from "@/store/sessionStore";
import { surfaceTokens } from "@/styles/tokens";

const WS_URL = process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8765/ws";

export function BridgeReconnectBanner() {
  const connectionStatus = useSessionStore((s) => s.connectionStatus);
  const bridgeHasEverConnected = useSessionStore((s) => s.bridgeHasEverConnected);
  const bridgeReconnectAttempt = useSessionStore((s) => s.bridgeReconnectAttempt);
  const bridgeReconnectFatal = useSessionStore((s) => s.bridgeReconnectFatal);
  const bumpWsBootRetry = useSessionStore((s) => s.bumpWsBootRetry);
  const peekLiveLog = useSessionStore((s) => s.peekLiveLog);

  const showBanner =
    bridgeHasEverConnected &&
    connectionStatus !== "connected" &&
    !bridgeReconnectFatal;

  if (!showBanner && !bridgeReconnectFatal) return null;

  return (
    <>
      {showBanner && (
        <div
          className="pointer-events-none fixed left-0 right-0 top-12 z-[35] flex justify-center px-4"
          role="status"
          aria-live="polite"
        >
          <div
            className="enterprise-card pointer-events-auto flex max-w-[720px] flex-wrap items-center gap-3 rounded-sm border border-brand-warning/40 bg-brand-black/90 px-4 py-2 text-xs text-brand-text shadow-lg backdrop-blur-sm"
            style={{ borderColor: `${surfaceTokens.floating}66` }}
          >
            <span className="font-semibold text-brand-warning">Connection lost</span>
            <span className="text-brand-muted">
              attempting to reconnect… (attempt {bridgeReconnectAttempt} of 5)
            </span>
          </div>
        </div>
      )}

      {bridgeReconnectFatal && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 px-4 backdrop-blur-[2px]"
          role="alertdialog"
          aria-modal="true"
          aria-labelledby="reconnect-fatal-title"
        >
          <div className="enterprise-card max-h-[min(520px,90vh)] w-full max-w-lg overflow-y-auto rounded-sm border border-brand-border bg-brand-black/95 p-5 shadow-2xl">
            <h2 id="reconnect-fatal-title" className="ui-title text-sm text-brand-text">
              Unable to restore bridge connection
            </h2>
            <p className="mt-2 text-xs leading-relaxed text-brand-muted">
              The UI stopped auto-reconnect after five attempts. Verify the backend process is running,
              port <span className="font-mono text-brand-text">8765</span> is reachable, and{" "}
              <span className="font-mono text-brand-text">NEXT_PUBLIC_WS_URL</span> matches your deployment (
              currently <span className="break-all font-mono text-[11px] text-brand-accent">{WS_URL}</span>).
            </p>
            <ul className="mt-3 list-inside list-disc space-y-1 text-[11px] text-brand-muted">
              <li>Confirm <span className="font-mono text-brand-text">uvicorn</span> is listening on the expected host.</li>
              <li>Check VPN / firewall rules if connecting across machines.</li>
              <li>Use Live Log for the exact disconnect sequence.</li>
            </ul>
            <div className="mt-4 flex flex-wrap gap-2">
              <button type="button" onClick={() => bumpWsBootRetry()} className="btn-primary px-3 py-1.5 text-xs font-semibold">
                Retry connection
              </button>
              <button type="button" onClick={() => peekLiveLog()} className="btn-enterprise px-3 py-1.5 text-xs">
                Open logs
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
