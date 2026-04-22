"use client";

import dynamic from "next/dynamic";
import { ChatPanel } from "@/components/panels/ChatPanel";
import { DTCPanel } from "@/components/panels/DTCPanel";
import { DiagnosisPanel } from "@/components/panels/DiagnosisPanel";
import { ConfirmationGate } from "@/components/panels/ConfirmationRequest";
import { SensorDashboard } from "@/components/panels/SensorDashboard";
import { WorkflowPanel } from "@/components/panels/WorkflowPanel";
import { XRayToggle } from "@/components/twin/XRayToggle";
import { useSessionStore } from "@/store/sessionStore";

const VehicleScene = dynamic(
  () => import("@/components/twin/VehicleScene").then((m) => m.VehicleScene),
  { ssr: false },
);

/** Toast shown when the backend escalates to technician */
function EscalationToast() {
  const status = useSessionStore((s) => s.escalationStatus);
  const setStatus = useSessionStore((s) => s.setEscalationStatus);

  if (!status) return null;

  return (
    <div className="absolute bottom-12 left-1/2 z-20 -translate-x-1/2">
      <div className="flex items-center gap-3 rounded-xl border border-orange-700/40 bg-orange-950/90 px-4 py-3 shadow-2xl backdrop-blur-sm">
        <svg
          className="h-4 w-4 shrink-0 text-orange-400"
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
          strokeWidth={2}
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z"
          />
        </svg>
        <div>
          <p className="text-xs font-semibold text-orange-300">Escalated to technician</p>
          <p className="text-[11px] text-orange-400/80">{status}</p>
        </div>
        <button
          onClick={() => setStatus(null)}
          className="ml-2 text-orange-500 transition-colors hover:text-orange-300"
          aria-label="Dismiss"
        >
          <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
          </svg>
        </button>
      </div>
    </div>
  );
}

export default function Home() {
  return (
    // lg+: 3D twin takes remaining width, chat fixed 400px right
    // <lg: stacked (3D top 55vh, chat bottom 45vh)
    <main className="flex h-screen w-screen flex-col overflow-hidden lg:flex-row">

      {/* ── 3D Twin column ─────────────────────────────────────────────────── */}
      <div className="relative flex h-[55vh] w-full flex-col lg:h-full lg:flex-1">

        {/* 3D canvas fills the column above the sensor dashboard */}
        <div className="relative flex-1 overflow-hidden">
          <VehicleScene />

          {/* Top-left: DTC fault-code panel */}
          <div className="absolute left-3 top-3 z-10 pointer-events-auto">
            <DTCPanel />
          </div>

          {/* Top-right: X-ray toggle */}
          <div className="absolute right-3 top-3 z-10">
            <XRayToggle />
          </div>

          {/* Center-top: Diagnosis panel (visible only when diagnoses exist) */}
          <div className="pointer-events-none absolute inset-x-0 top-3 z-10 flex justify-center px-3 lg:left-80 lg:right-0">
            <DiagnosisPanel />
          </div>

          {/* Bottom-center toast for escalations */}
          <EscalationToast />

          {/* Bottom workflow rail while troubleshoot is active */}
          <div className="pointer-events-none absolute inset-x-0 bottom-0 z-20">
            <WorkflowPanel />
          </div>
        </div>

        {/* Sensor dashboard — sits at the bottom of the 3D column */}
        <SensorDashboard />
      </div>

      {/* ── Chat sidebar ───────────────────────────────────────────────────── */}
      <div className="h-[45vh] w-full shrink-0 lg:h-full lg:w-[400px]">
        <ChatPanel />
      </div>

      {/* ── Blocking confirmation modal ─────────────────────────────────────── */}
      <ConfirmationGate />
    </main>
  );
}
