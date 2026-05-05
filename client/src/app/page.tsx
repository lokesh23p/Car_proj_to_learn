"use client";

import dynamic from "next/dynamic";
import { useState } from "react";
import { BottomRail } from "@/components/layout/BottomRail";
import { CriticalAlertBanner } from "@/components/alerts/CriticalAlertBanner";
import { ChatPanel } from "@/components/panels/ChatPanel";
import { DTCPanel } from "@/components/panels/DTCPanel";
import { ConfirmationGate } from "@/components/panels/ConfirmationRequest";
import { XRayToggle } from "@/components/twin/XRayToggle";
import { VehicleHeader } from "@/components/layout/VehicleHeader";
import { surfaceTokens } from "@/styles/tokens";
import { useSceneStore } from "@/store/sceneStore";

const VehicleScene = dynamic(
  () => import("@/components/twin/VehicleScene").then((m) => m.VehicleScene),
  { ssr: false },
);

export default function Home() {
  const [leftOverlayOpen, setLeftOverlayOpen] = useState(false);
  const xrayMode = useSceneStore((s) => s.xrayMode);

  return (
    <main
      className="relative h-screen w-screen overflow-hidden"
      style={{ backgroundColor: surfaceTokens.base }}
    >
      <div
        className="flex h-full w-full items-center justify-center px-6 text-center min-[1280px]:hidden"
        style={{ backgroundColor: surfaceTokens.base }}
      >
        <div
          className="rounded-lg border px-5 py-4"
          style={{
            backgroundColor: surfaceTokens.raised,
            borderColor: surfaceTokens.elevated,
          }}
        >
          <p className="text-sm font-semibold text-brand-text">Minimum resolution: 1280px wide</p>
        </div>
      </div>

      <div className="hidden h-full w-full min-[1280px]:block">
        <VehicleHeader />
        <CriticalAlertBanner />

        <div className="mt-12 grid h-[calc(100vh-48px)] grid-cols-[clamp(240px,18vw,320px)_minmax(480px,1fr)_clamp(300px,22vw,400px)] grid-rows-[minmax(0,1fr)_auto] max-[1044px]:grid-cols-[48px_minmax(480px,1fr)_clamp(300px,22vw,400px)]">
          <aside
            className="min-h-0 overflow-y-auto border-r p-3 max-[1044px]:p-0"
            style={{
              backgroundColor: surfaceTokens.raised,
              borderColor: surfaceTokens.elevated,
            }}
          >
            <div className="autodiag-panel-fill max-[1044px]:hidden">
              <DTCPanel />
            </div>
            <div className="hidden h-full items-start justify-center pt-3 max-[1044px]:flex">
              <button
                type="button"
                onClick={() => setLeftOverlayOpen(true)}
                className="flex h-9 w-9 items-center justify-center rounded-md border text-brand-text transition-colors hover:bg-brand-surface"
                style={{
                  backgroundColor: surfaceTokens.raised,
                  borderColor: surfaceTokens.elevated,
                }}
                aria-label="Open fault codes"
                title="Fault Codes"
              >
                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v4m0 4h.01M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
                </svg>
              </button>
            </div>
          </aside>

          <section
            className="relative min-h-0 min-w-[480px] overflow-hidden border-2"
            style={{
              borderColor: xrayMode ? "#A8D8FF" : "transparent",
              transition: "border-color 200ms ease",
            }}
          >
            <VehicleScene />
            {xrayMode && (
              <div
                className="animate-xray-pulse pointer-events-none absolute left-3 top-3 z-10 font-mono text-[10px] font-semibold tracking-widest"
                style={{ color: "#A8D8FF" }}
              >
                X-RAY MODE
              </div>
            )}
            <div className="absolute right-3 top-3 z-10">
              <XRayToggle />
            </div>
          </section>

          <aside
            id="autodiag-right-panel"
            className="min-h-0 overflow-y-auto border-l"
            style={{
              backgroundColor: surfaceTokens.raised,
              borderColor: surfaceTokens.elevated,
            }}
          >
            <ChatPanel />
          </aside>

          <section
            className="col-span-3 max-h-[35vh] min-h-12 overflow-y-auto border-t"
            style={{
              backgroundColor: surfaceTokens.raised,
              borderColor: surfaceTokens.elevated,
            }}
          >
            <BottomRail />
          </section>
        </div>

        {leftOverlayOpen && (
          <div
            className="fixed bottom-0 left-12 top-12 z-30 hidden w-[min(320px,calc(100vw-48px))] overflow-y-auto border-r p-3 shadow-2xl max-[1044px]:block"
            style={{
              backgroundColor: surfaceTokens.raised,
              borderColor: surfaceTokens.elevated,
            }}
          >
            <div className="mb-3 flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wide text-brand-muted">
                Fault Codes
              </span>
              <button
                type="button"
                onClick={() => setLeftOverlayOpen(false)}
                className="flex h-8 w-8 items-center justify-center rounded-md text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
                aria-label="Close fault codes"
              >
                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
                </svg>
              </button>
            </div>
            <div className="autodiag-panel-fill">
              <DTCPanel />
            </div>
          </div>
        )}
      </div>

      {/* ── Blocking confirmation modal ─────────────────────────────────────── */}
      <ConfirmationGate />
    </main>
  );
}
