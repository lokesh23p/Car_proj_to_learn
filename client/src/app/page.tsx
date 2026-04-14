"use client";

import dynamic from "next/dynamic";
import { useSessionStore } from "@/store/sessionStore";
import { XRayToggle } from "@/components/twin/XRayToggle";

const VehicleScene = dynamic(
  () => import("@/components/twin/VehicleScene").then((m) => m.VehicleScene),
  { ssr: false },
);

export default function Home() {
  const status = useSessionStore((s) => s.connectionStatus);
  const sessionId = useSessionStore((s) => s.sessionId);

  const statusColor =
    status === "connected"
      ? "text-green-400"
      : status === "connecting"
        ? "text-yellow-400"
        : status === "error"
          ? "text-red-400"
          : "text-neutral-500";

  return (
    <main className="relative h-screen w-screen overflow-hidden">
      <div className="absolute left-4 top-4 z-10 rounded-md border border-neutral-800 bg-neutral-900/80 px-3 py-2 font-mono text-xs backdrop-blur">
        <div>
          AutoDiag · ws: <span className={statusColor}>{status}</span>
        </div>
        <div className="text-neutral-500">session: {sessionId}</div>
      </div>
      <div className="absolute right-4 top-4 z-10">
        <XRayToggle />
      </div>
      <VehicleScene />
    </main>
  );
}
