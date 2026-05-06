"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useSpring } from "@react-spring/three";
import { Vector3 } from "three";

import { useSceneStore } from "@/store/sceneStore";
import { useSessionStore } from "@/store/sessionStore";
import { orderChangedPartUids } from "./explodedSequencing";

const CHAIN_PART_DELAY_MS = 180;
const POSITION_EPSILON_SQ = 0.000001;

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
  estimated_time_min?: number;
  tools_required?: string[];
  steps: Step[];
}

interface DisassemblyDoc {
  schema_version: number;
  asset_id: string;
  sequences: Record<string, Sequence>;
}

interface ExplosionTargetPlan {
  positions: Map<string, Vector3>;
  animationOrder: string[];
}

async function safeJson<T>(resp: Response): Promise<T | null> {
  const raw = await resp.text();
  if (!raw.trim()) return null;
  return JSON.parse(raw) as T;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

// ─── component ───────────────────────────────────────────────────────
interface ExplodedViewProps {
  onStepComplete?: () => void;
}

export function ExplodedView({ onStepComplete }: ExplodedViewProps) {
  const vehicleId = useSceneStore((s) => s.vehicleId);
  const setAnimationSettled = useSceneStore((s) => s.setAnimationSettled);
  const partRegistry = useSceneStore((s) => s.partRegistry);
  const explodedStep = useSceneStore((s) => s.explodedStep);
  const activeSequenceId = useSceneStore((s) => s.activeSequenceId);
  const runtimeSteps = useSessionStore((s) => s.repairSteps);
  const [doc, setDoc] = useState<DisassemblyDoc | null>(null);
  const targetMapRef = useRef<Map<string, Vector3>>(new Map());
  const lastAnimatedStepRef = useRef<number | null>(null);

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
        return safeJson<DisassemblyDoc>(r);
      })
      .then((json) => {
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

  const targetPlan = useMemo<ExplosionTargetPlan>(() => {
    const map = new Map<string, Vector3>();
    const animationOrder: string[] = [];
    if (explodedStep == null) return { positions: map, animationOrder };

    const hasRuntimeMotion = runtimeSteps.some(
      (s) => Array.isArray(s.motion) && s.motion.length > 0,
    );
    if (hasRuntimeMotion) {
      const upTo = Math.max(0, explodedStep);
      let explodeCount = 0;
      for (const step of runtimeSteps) {
        const isExplode = step["3d_action"] === "explode";
        const stepMotion = step.motion ?? [];
        if (!isExplode || stepMotion.length === 0) {
          continue;
        }
        explodeCount += 1;
        if (explodeCount > upTo) break;
        const isCurrentExplodeStep = explodeCount === upTo;
        for (const item of stepMotion) {
          const axis = new Vector3(
            item.removal_axis[0],
            item.removal_axis[1],
            item.removal_axis[2],
          );
          if (axis.lengthSq() === 0) continue;
          axis.normalize().multiplyScalar(item.explosion_distance);
          const uid = item.part_uid;
          const part = partRegistry.get(uid);
          if (!part) continue;
          const base = new Vector3(
            part.originalPosition[0],
            part.originalPosition[1],
            part.originalPosition[2],
          );
          const existing = map.get(uid) ?? base;
          map.set(uid, existing.clone().add(axis));
          if (isCurrentExplodeStep) animationOrder.push(uid);
        }
      }
      return { positions: map, animationOrder };
    }

    if (!doc || !activeSequenceId) return { positions: map, animationOrder };

    const sequence = doc.sequences[activeSequenceId];
    if (!sequence) {
      console.warn("[exploded] unknown sequence:", activeSequenceId);
      return { positions: map, animationOrder };
    }

    const upTo = Math.min(explodedStep, sequence.steps.length);
    for (const step of sequence.steps) {
      if (step.index > upTo) break;
      const isCurrentStep = step.index === upTo;
      const axis = new Vector3(
        step.removal_axis[0],
        step.removal_axis[1],
        step.removal_axis[2],
      );
      if (axis.lengthSq() === 0) continue;
      axis.normalize().multiplyScalar(step.explosion_distance);
      for (const uid of step.part_uids) {
        const part = partRegistry.get(uid);
        if (!part) continue;
        const base = new Vector3(
          part.originalPosition[0],
          part.originalPosition[1],
          part.originalPosition[2],
        );
        const existing = map.get(uid) ?? base;
        map.set(uid, existing.clone().add(axis));
        if (isCurrentStep) animationOrder.push(uid);
      }
    }
    return { positions: map, animationOrder };
  }, [doc, explodedStep, activeSequenceId, partRegistry, runtimeSteps]);

  const [{ progress }, api] = useSpring(() => ({
    from: { progress: 1 },
    to: { progress: 1 },
    config: { tension: 170, friction: 26, precision: 0.001 },
  }));

  useEffect(() => {
    let cancelled = false;
    targetMapRef.current = targetPlan.positions;
    const fromMap = new Map<string, Vector3>();
    for (const [uid, part] of partRegistry) {
      fromMap.set(uid, part.meshRef.position.clone());
    }
    const toMap = new Map<string, Vector3>();
    for (const [uid, part] of partRegistry) {
      const original = new Vector3(
        part.originalPosition[0],
        part.originalPosition[1],
        part.originalPosition[2],
      );
      toMap.set(uid, targetPlan.positions.get(uid)?.clone() ?? original);
    }

    const changedUids: string[] = [];
    for (const [uid] of partRegistry) {
      const from = fromMap.get(uid);
      const to = toMap.get(uid);
      if (!from || !to) continue;
      if (from.distanceToSquared(to) > POSITION_EPSILON_SQ) {
        changedUids.push(uid);
      }
    }
    const orderedChangedUids = orderChangedPartUids(
      changedUids,
      targetPlan.animationOrder,
    );

    const animateUids = async (uids: string[]) => {
      await api.start({
        from: { progress: 0 },
        to: { progress: 1 },
        config: { tension: 170, friction: 26, precision: 0.001 },
        onChange: ({ value }) => {
          if (cancelled) return;
          const p = Number(value.progress ?? 1);
          for (const uid of uids) {
            const part = partRegistry.get(uid);
            const from = fromMap.get(uid);
            const to = toMap.get(uid);
            if (!part || !from || !to) continue;
            part.meshRef.position.set(
              from.x + (to.x - from.x) * p,
              from.y + (to.y - from.y) * p,
              from.z + (to.z - from.z) * p,
            );
          }
        },
      });
      for (const uid of uids) {
        const part = partRegistry.get(uid);
        const target = toMap.get(uid);
        if (!part || !target) continue;
        part.meshRef.position.copy(target);
      }
    };

    const runAnimation = async () => {
      setAnimationSettled(false);
      try {
        if (orderedChangedUids.length === 0) {
          for (const [uid, part] of partRegistry) {
            const target = toMap.get(uid);
            if (!target) continue;
            part.meshRef.position.copy(target);
          }
        } else {
          for (let i = 0; i < orderedChangedUids.length; i += 1) {
            if (cancelled) return;
            if (i > 0) await sleep(CHAIN_PART_DELAY_MS);
            if (cancelled) return;
            await animateUids([orderedChangedUids[i]]);
          }
        }
      } catch (err) {
        console.warn("[exploded] animation interrupted; snapping to target", err);
        for (const [uid, part] of partRegistry) {
          const target = toMap.get(uid);
          if (!target) continue;
          part.meshRef.position.copy(target);
        }
      } finally {
        if (cancelled) return;
        setAnimationSettled(true);
        if (lastAnimatedStepRef.current !== explodedStep) {
          lastAnimatedStepRef.current = explodedStep;
          onStepComplete?.();
        }
      }
    };

    void runAnimation();
    return () => {
      cancelled = true;
      api.stop();
      // If a run is cancelled mid-spring (step change/unmount), avoid leaving
      // meshes stranded between keyframes.
      for (const [uid, part] of partRegistry) {
        const target = toMap.get(uid);
        if (!target) continue;
        part.meshRef.position.copy(target);
      }
    };
  }, [targetPlan, explodedStep, partRegistry, api, setAnimationSettled, onStepComplete]);

  useEffect(() => {
    for (const [uid, part] of partRegistry) {
      const target = targetMapRef.current.get(uid);
      if (target) continue;
      part.meshRef.position.set(
        part.originalPosition[0],
        part.originalPosition[1],
        part.originalPosition[2],
      );
    }
    return () => {
      for (const [, part] of partRegistry) {
        part.meshRef.position.set(
          part.originalPosition[0],
          part.originalPosition[1],
          part.originalPosition[2],
        );
      }
    };
  }, [partRegistry]);

  // Keep spring object "used" so it isn't optimized out.
  void progress;
  return null;
}
