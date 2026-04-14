"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useFrame } from "@react-three/fiber";
import { Vector3 } from "three";

import { useSceneStore } from "@/store/sceneStore";

// ─── disassembly JSON shape ──────────────────────────────────────────

interface Step {
  index: number;
  instruction: string;
  part_uids: string[];
  removal_axis: [number, number, number];
  explosion_distance: number;
  tools?: string[];
  torque_nm?: number | null;
  warning?: string | null;
}

interface Sequence {
  title: string;
  estimated_minutes?: number;
  required_tools?: string[];
  steps: Step[];
}

interface DisassemblyDoc {
  schema_version: number;
  asset_id: string;
  sequences: Record<string, Sequence>;
}

// ─── spring tuning ───────────────────────────────────────────────────
//
// react-spring tension=170 / friction=26 with mass=1 is critically damped:
//   ω₀ = √(k/m) = √170 ≈ 13.04 rad/s
//   ζ  = c / (2·√(k·m)) = 26 / (2·√170) ≈ 0.997
//
// We approximate that response with a frame-rate-independent lerp:
//   alpha = 1 - exp(-dt / τ),   τ = 1 / ω₀ ≈ 0.077 s
// Settles in roughly 4·τ ≈ 0.3 s, no overshoot. Avoids carrying per-part
// velocity state and dodges react-spring's awkward dynamic-array API.

const TIME_CONSTANT = 1 / Math.sqrt(170); // ≈ 0.0767 s
const SETTLE_THRESHOLD_SQ = 1e-8;

// ─── component ───────────────────────────────────────────────────────

/**
 * ExplodedView — drives per-part offsets from the active disassembly sequence.
 *
 * Loads `/assets/vehicles/{vehicleId}/disassembly_sequences.json`, computes a
 * Map<part_uid, offset> from steps 1..explodedStep, and on each frame lerps
 * every registry mesh's position toward `originalPosition + offset`.
 *
 * When `explodedStep === null` every part lerps back to its original position.
 */
export function ExplodedView() {
  const vehicleId = useSceneStore((s) => s.vehicleId);
  const [doc, setDoc] = useState<DisassemblyDoc | null>(null);

  // ── load JSON when vehicle changes ───────────────────────────
  useEffect(() => {
    if (!vehicleId) {
      setDoc(null);
      return;
    }
    let cancelled = false;
    const url = `/assets/vehicles/${vehicleId}/disassembly_sequences.json`;
    fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
        return r.json();
      })
      .then((json: DisassemblyDoc) => {
        if (!cancelled) setDoc(json);
      })
      .catch((err) => {
        console.warn("[exploded] failed to load", url, err);
        if (!cancelled) setDoc(null);
      });
    return () => {
      cancelled = true;
    };
  }, [vehicleId]);

  // Subscribe directly so the offset map recomputes when either changes.
  const explodedStep = useSceneStore((s) => s.explodedStep);
  const activeSequenceId = useSceneStore((s) => s.activeSequenceId);

  // ── derive per-part target offsets ───────────────────────────
  const offsets = useMemo(() => {
    const map = new Map<string, Vector3>();
    if (!doc || explodedStep == null || !activeSequenceId) return map;

    const sequence = doc.sequences[activeSequenceId];
    if (!sequence) {
      console.warn("[exploded] unknown sequence:", activeSequenceId);
      return map;
    }

    const upTo = Math.min(explodedStep, sequence.steps.length);
    for (const step of sequence.steps) {
      if (step.index > upTo) break;
      const axis = new Vector3(
        step.removal_axis[0],
        step.removal_axis[1],
        step.removal_axis[2],
      );
      if (axis.lengthSq() === 0) continue;
      axis.normalize().multiplyScalar(step.explosion_distance);
      for (const uid of step.part_uids) {
        const existing = map.get(uid);
        if (existing) existing.add(axis);
        else map.set(uid, axis.clone());
      }
    }
    return map;
  }, [doc, explodedStep, activeSequenceId]);

  // ── per-frame lerp toward (origin + offset) ──────────────────
  // Using refs to avoid React re-renders on every animation tick.
  const targetVec = useRef(new Vector3());
  const originVec = useRef(new Vector3());

  useFrame((_state, dt) => {
    const partRegistry = useSceneStore.getState().partRegistry;
    if (partRegistry.size === 0) return;

    // Frame-rate-independent damping factor.
    const alpha = 1 - Math.exp(-dt / TIME_CONSTANT);

    for (const part of partRegistry.values()) {
      const mesh = part.meshRef;
      const origin = originVec.current.set(
        part.originalPosition[0],
        part.originalPosition[1],
        part.originalPosition[2],
      );
      const offset = offsets.get(part.partUid);
      const target = targetVec.current.copy(origin);
      if (offset) target.add(offset);

      if (mesh.position.distanceToSquared(target) < SETTLE_THRESHOLD_SQ) {
        mesh.position.copy(target);
        continue;
      }
      mesh.position.lerp(target, alpha);
    }
  });

  return null;
}
