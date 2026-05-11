"use client";

import {
  useId,
  useMemo,
  type ReactNode,
} from "react";

import { useSceneStore } from "@/store/sceneStore";
import { useSessionStore } from "@/store/sessionStore";
import { useTelemetryStore, type PidReading } from "@/store/telemetryStore";

import "./hud-vehicle-ring.css";

/** One HUD click ≈ this `camera-controls` dolly distance (positive = zoom in). */
const HUD_DOLLY_IN = 0.92;
const HUD_DOLLY_OUT = -0.92;

/** Horizontal orbit nudge (radians); sign matches `CameraController` idle auto-rotate. */
const HUD_ORBIT_LEFT = -0.14;
const HUD_ORBIT_RIGHT = 0.14;

/** Orange HUD arc: same geometry as legacy full sweep, trimmed by repair progress when workflow is active. */
function repairProgressArcPath(cx: number, cy: number, r: number, progress01: number): string {
  const p = Math.min(1, Math.max(0, progress01));
  const startAngle = (130 * Math.PI) / 180;
  const sweep = ((280 * Math.PI) / 180) * p;
  if (sweep < 0.02) return "";
  const endAngle = startAngle + sweep;
  const x1 = cx + r * Math.cos(startAngle);
  const y1 = cy + r * Math.sin(startAngle);
  const x2 = cx + r * Math.cos(endAngle);
  const y2 = cy + r * Math.sin(endAngle);
  const largeArc = sweep > Math.PI ? 1 : 0;
  return [
    `M ${x1.toFixed(2)} ${y1.toFixed(2)}`,
    `A ${r} ${r} 0 ${largeArc} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`,
  ].join(" ");
}

function pickSpeedKmh(livePids: Map<string, PidReading>) {
  return (
    livePids.get("0D") ??
    livePids.get("VEHICLE_SPEED") ??
    livePids.get("vehicle_speed") ??
    [...livePids.values()].find(
      (r) =>
        /speed/i.test(r.name) ||
        (typeof r.unit === "string" && r.unit.toLowerCase().includes("km")),
    )
  );
}

function truncHud(s: string, max: number): string {
  const t = s.replace(/\s+/g, " ").trim();
  if (t.length <= max) return t;
  return `${t.slice(0, Math.max(0, max - 1))}…`;
}

/** Sci-fi HUD ring: SVG chrome + circular clip region for the 3D canvas. */
export function HudVehicleRing({ children }: { children: ReactNode }) {
  const uid = useId().replace(/:/g, "");
  const glowSoftId = `glow-soft-${uid}`;

  const connectionStatus = useSessionStore((s) => s.connectionStatus);
  const vin = useSessionStore((s) => s.vin);
  const sessionId = useSessionStore((s) => s.sessionId);
  const vehicleProfileId = useSessionStore((s) => s.vehicleProfileId);
  const vehicleModel = useSessionStore((s) => s.vehicleModel);
  const isWorkflowActive = useSessionStore((s) => s.isWorkflowActive);
  const activeRepairStep = useSessionStore((s) => s.activeRepairStep);
  const repairSteps = useSessionStore((s) => s.repairSteps);

  const livePids = useTelemetryStore((s) => s.livePids);
  const peekSensorRail = useSessionStore((s) => s.peekSensorRail);

  const nextExplodeStep = useSceneStore((s) => s.nextExplodeStep);
  const prevExplodeStep = useSceneStore((s) => s.prevExplodeStep);
  const animSettled = useSceneStore((s) => s.animationSettled);
  const requestCameraDolly = useSceneStore((s) => s.requestCameraDolly);
  const requestCameraRotateAzimuth = useSceneStore((s) => s.requestCameraRotateAzimuth);

  const rpmReading = livePids.get("RPM");
  const rpmDisplay =
    rpmReading !== undefined ? Math.round(rpmReading.value).toLocaleString() : "—";

  const speedReading = pickSpeedKmh(livePids);
  const speedDisplay =
    speedReading !== undefined
      ? `${Math.round(speedReading.value)} ${speedReading.unit || "km/h"}`
      : "— km/h";

  const coolantReading = livePids.get("COOLANT_TEMP");
  const coolantDisplay =
    coolantReading !== undefined
      ? `${Number(coolantReading.value).toFixed(1)} ${coolantReading.unit || "°C"}`
      : "—";

  const batteryReading = livePids.get("BATTERY");
  const batteryDisplay =
    batteryReading !== undefined
      ? `${Number(batteryReading.value).toFixed(2)} ${batteryReading.unit || "V"}`
      : "—";

  const obdTop =
    connectionStatus === "connected" && livePids.size > 0
      ? "OBD·II LIVE"
      : connectionStatus === "connected"
        ? "OBD·II READY"
        : "OBD·II IDLE";

  const vinLine = (() => {
    if (!vin || vin === "MANUAL") return "VIN · SIM / MANUAL";
    const tail = vehicleModel ? ` · ${vehicleModel}` : "";
    return `VIN · ${vin}${tail}`;
  })();

  const currentRepairStep = useMemo(
    () => repairSteps.find((st) => st.index === activeRepairStep),
    [repairSteps, activeRepairStep],
  );

  const repairHud = useMemo(() => {
    if (!isWorkflowActive || !currentRepairStep || repairSteps.length === 0) return null;
    return {
      topLabel: `REPAIR · STEP ${activeRepairStep}/${repairSteps.length}`,
      topHint:
        currentRepairStep.estimated_minutes > 0
          ? `~${currentRepairStep.estimated_minutes} MIN EST`
          : currentRepairStep["3d_action"]?.toUpperCase() ?? "IN PROGRESS",
      bottomPrimary: truncHud(currentRepairStep.instruction, 96),
      bottomHint: vinLine,
      leftLabel: currentRepairStep.torque_nm != null ? "TORQUE" : "COOLANT",
      leftValue:
        currentRepairStep.torque_nm != null
          ? `${currentRepairStep.torque_nm} Nm`
          : coolantDisplay,
      rightLabel: "BATTERY",
      rightValue: batteryDisplay,
    };
  }, [
    isWorkflowActive,
    currentRepairStep,
    repairSteps.length,
    activeRepairStep,
    vinLine,
    coolantDisplay,
    batteryDisplay,
  ]);

  const sessionTail = sessionId.replace(/\W/g, "").slice(-4) || "---";

  const tickElements = useMemo(() => {
    const cx = 210;
    const cy = 210;
    const r = 200;
    const total = 72;
    const lines: React.ReactNode[] = [];
    for (let i = 0; i < total; i++) {
      const angle = (i / total) * 2 * Math.PI - Math.PI / 2;
      const isMajor = i % 9 === 0;
      const isMed = i % 3 === 0;
      const len = isMajor ? 12 : isMed ? 7 : 4;
      const opacity = isMajor ? 0.9 : isMed ? 0.6 : 0.3;
      const x1 = cx + (r - len) * Math.cos(angle);
      const y1 = cy + (r - len) * Math.sin(angle);
      const x2 = cx + r * Math.cos(angle);
      const y2 = cy + r * Math.sin(angle);
      lines.push(
        <line
          key={i}
          x1={x1.toFixed(2)}
          y1={y1.toFixed(2)}
          x2={x2.toFixed(2)}
          y2={y2.toFixed(2)}
          stroke={`rgba(255,109,0,${opacity})`}
          strokeWidth={isMajor ? 2 : 1}
        />,
      );
    }
    return lines;
  }, []);

  const repairArcProgress = useMemo(() => {
    if (!isWorkflowActive || repairSteps.length === 0) return 1;
    return Math.min(1, Math.max(0, activeRepairStep / repairSteps.length));
  }, [isWorkflowActive, activeRepairStep, repairSteps.length]);

  const progressD = useMemo(() => {
    const cx = 210;
    const cy = 210;
    const r = 155;
    return repairProgressArcPath(cx, cy, r, repairArcProgress);
  }, [repairArcProgress]);

  return (
    <div className="hud-ring-layout">
      <div className="hud-ring">
        <svg className="hud-ring__svg" viewBox="0 0 420 420" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <filter id={glowSoftId} x="-30%" y="-30%" width="160%" height="160%">
              <feGaussianBlur stdDeviation="2.5" result="b" />
              <feMerge>
                <feMergeNode in="b" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>

          <g className="layer-ticks">
            <circle
              cx="210"
              cy="210"
              r="200"
              fill="none"
              stroke="rgba(255,109,0,0.15)"
              strokeWidth="1"
            />
            <g>{tickElements}</g>
          </g>

          <circle
            cx="210"
            cy="210"
            r="190"
            fill="none"
            stroke="rgba(0,229,255,0.55)"
            strokeWidth="1.5"
            filter={`url(#${glowSoftId})`}
          />

          <path
            d="M 210 22 A 188 188 0 0 1 398 210"
            fill="none"
            stroke="rgba(0,229,255,0.8)"
            strokeWidth="2"
            filter={`url(#${glowSoftId})`}
          />
          <path
            d="M 210 398 A 188 188 0 0 1 22 210"
            fill="none"
            stroke="rgba(0,229,255,0.8)"
            strokeWidth="2"
            filter={`url(#${glowSoftId})`}
          />

          <g className="layer-dashes">
            <circle
              cx="210"
              cy="210"
              r="175"
              fill="none"
              stroke="rgba(0,229,255,0.25)"
              strokeWidth="1"
              strokeDasharray="5 10"
            />
          </g>

          <circle
            cx="210"
            cy="210"
            r="160"
            fill="none"
            stroke="rgba(0,229,255,0.60)"
            strokeWidth="1.5"
            filter={`url(#${glowSoftId})`}
          />

          <circle
            className="layer-glow"
            cx="210"
            cy="210"
            r="152"
            fill="none"
            stroke="rgba(0,229,255,0.08)"
            strokeWidth="16"
          />

          <circle
            cx="210"
            cy="210"
            r="147"
            fill="rgba(0,5,18,0.96)"
            stroke="rgba(0,229,255,0.65)"
            strokeWidth="1.5"
          />

          <line x1="210" y1="48" x2="210" y2="75" stroke="rgba(0,229,255,0.55)" strokeWidth="1" />
          <line x1="210" y1="345" x2="210" y2="372" stroke="rgba(0,229,255,0.55)" strokeWidth="1" />
          <line x1="48" y1="210" x2="75" y2="210" stroke="rgba(0,229,255,0.55)" strokeWidth="1" />
          <line x1="345" y1="210" x2="372" y2="210" stroke="rgba(0,229,255,0.55)" strokeWidth="1" />

          <line x1="120" y1="80" x2="132" y2="92" stroke="rgba(255,109,0,0.80)" strokeWidth="2" />
          <line x1="300" y1="80" x2="288" y2="92" stroke="rgba(255,109,0,0.80)" strokeWidth="2" />
          <line x1="120" y1="340" x2="132" y2="328" stroke="rgba(255,109,0,0.80)" strokeWidth="2" />
          <line x1="300" y1="340" x2="288" y2="328" stroke="rgba(255,109,0,0.80)" strokeWidth="2" />

          <line x1="48" y1="196" x2="68" y2="196" stroke="rgba(0,229,255,0.45)" strokeWidth="1" />
          <line x1="48" y1="224" x2="68" y2="224" stroke="rgba(0,229,255,0.45)" strokeWidth="1" />
          <rect x="44" y="196" width="4" height="28" fill="rgba(0,229,255,0.30)" />

          <line x1="352" y1="196" x2="372" y2="196" stroke="rgba(0,229,255,0.45)" strokeWidth="1" />
          <line x1="352" y1="224" x2="372" y2="224" stroke="rgba(0,229,255,0.45)" strokeWidth="1" />
          <rect x="372" y="196" width="4" height="28" fill="rgba(0,229,255,0.30)" />

          <text
            x="338"
            y="363"
            fontFamily="var(--t8-font-mono, 'Share Tech Mono', monospace)"
            fontSize="9"
            fill="rgba(0,229,255,0.50)"
          >
            {sessionTail}
          </text>

          <rect x="240" y="46" width="22" height="4" fill="rgba(0,229,255,0.35)" />
          <rect x="266" y="46" width="11" height="4" fill="rgba(0,229,255,0.60)" />
          <rect x="281" y="46" width="16" height="4" fill="rgba(0,229,255,0.20)" />

          {progressD ? (
            <path
              d={progressD}
              fill="none"
              stroke="rgba(255,109,0,0.55)"
              strokeWidth="3"
              strokeLinecap="round"
              filter={`url(#${glowSoftId})`}
            />
          ) : null}
        </svg>

        <div className="hud-ring__quick-actions" aria-label="Twin HUD actions">
          <div className="hud-ring__control-column hud-ring__control-column--left" role="group" aria-label="Twin orbit and explode — left">
            <button
              type="button"
              className="hud-ring__action hud-ring__action--stacked"
              title="Orbit view left"
              onClick={() => requestCameraRotateAzimuth(HUD_ORBIT_LEFT)}
            >
              LEFT
            </button>
            <button
              type="button"
              className="hud-ring__action hud-ring__action--stacked"
              title="Zoom out (dolly away)"
              onClick={() => requestCameraDolly(HUD_DOLLY_OUT)}
            >
              Z−
            </button>
            <button
              type="button"
              className="hud-ring__action hud-ring__action--stacked"
              title="Previous exploded step"
              onClick={() => prevExplodeStep()}
            >
              EXP −
            </button>
          </div>
          <div className="hud-ring__control-column hud-ring__control-column--right" role="group" aria-label="Twin orbit and explode — right">
            <button
              type="button"
              className="hud-ring__action hud-ring__action--stacked"
              title="Orbit view right"
              onClick={() => requestCameraRotateAzimuth(HUD_ORBIT_RIGHT)}
            >
              RIGHT
            </button>
            <button
              type="button"
              className="hud-ring__action hud-ring__action--stacked"
              title="Zoom in (dolly toward vehicle)"
              onClick={() => requestCameraDolly(HUD_DOLLY_IN)}
            >
              Z+
            </button>
            <button
              type="button"
              className="hud-ring__action hud-ring__action--stacked"
              title="Next exploded step"
              onClick={() => nextExplodeStep()}
            >
              EXP +
            </button>
          </div>
          <div className="hud-ring__quick-actions__bottom">
            <button
              type="button"
              className="hud-ring__action hud-ring__action--bottom-bar"
              title="Scroll live telemetry rail into view"
              onClick={() => peekSensorRail()}
            >
              LIVE
            </button>
          </div>
        </div>

        <div className="hud-ring__model">
          <div className="hud-ring__model-inner hud-ring__model-inner--float">{children}</div>
        </div>

        <div className="hud-ring__tags">
          <div
            className="hud-tag v"
            style={{ top: 4, left: "50%", transform: "translateX(-50%)" }}
          >
            {repairHud ? (
              <div className="hud-tag__metric hud-tag__metric--center hud-tag__metric-card">
                <span className="hud-tag__metric-sub">{repairHud.topHint}</span>
                <span className="hud-tag__metric-label">{repairHud.topLabel}</span>
              </div>
            ) : (
              <span>{obdTop}</span>
            )}
          </div>
          {repairHud ? null : (
            <div
              className="hud-tag v bottom"
              style={{
                bottom: 4,
                left: "50%",
                transform: "translateX(-50%)",
                textAlign: "center",
              }}
            >
              <span>{vinLine}</span>
            </div>
          )}
          <div className="hud-tag h hud-tag--side">
            {repairHud ? (
              <div className="hud-tag__metric hud-tag__metric-card">
                <span className="hud-tag__metric-label">{repairHud.leftLabel}</span>
                <b className="hud-tag__metric-value">{repairHud.leftValue}</b>
              </div>
            ) : (
              <div className="hud-tag__metric hud-tag__metric-card">
                <span className="hud-tag__metric-label">RPM</span>
                <b className="hud-tag__metric-value">{rpmDisplay}</b>
              </div>
            )}
          </div>
          <div className="hud-tag h right hud-tag--side">
            {repairHud ? (
              <div className="hud-tag__metric hud-tag__metric--right hud-tag__metric-card">
                <span className="hud-tag__metric-label">{repairHud.rightLabel}</span>
                <b className="hud-tag__metric-value">{repairHud.rightValue}</b>
              </div>
            ) : (
              <div className="hud-tag__metric hud-tag__metric--right hud-tag__metric-card">
                <span className="hud-tag__metric-label">SPEED</span>
                <b className="hud-tag__metric-value">{speedDisplay}</b>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
