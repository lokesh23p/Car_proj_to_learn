"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useSpring } from "@react-spring/three";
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
  estimated_time_min?: number;
  tools_required?: string[];
  steps: Step[];
}

interface DisassemblyDoc {
  schema_version: number;
  asset_id: string;
  sequences: Record<string, Sequence>;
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

  const targetPositions = useMemo(() => {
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
        const part = partRegistry.get(uid);
        if (!part) continue;
        const base = new Vector3(
          part.originalPosition[0],
          part.originalPosition[1],
          part.originalPosition[2],
        );
        const existing = map.get(uid) ?? base;
        map.set(uid, existing.clone().add(axis));
      }
    }
    return map;
  }, [doc, explodedStep, activeSequenceId, partRegistry]);

  const [{ progress }, api] = useSpring(() => ({
    from: { progress: 1 },
    to: { progress: 1 },
    config: { tension: 170, friction: 26, precision: 0.001 },
    onRest: () => {
      if (!progress.idle) return;
      setAnimationSettled(true);
      if (lastAnimatedStepRef.current !== explodedStep) {
        lastAnimatedStepRef.current = explodedStep;
        onStepComplete?.();
      }
    },
  }));

  useEffect(() => {
    targetMapRef.current = targetPositions;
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
      toMap.set(uid, targetPositions.get(uid)?.clone() ?? original);
    }

    setAnimationSettled(false);
    api.start({
      from: { progress: 0 },
      to: { progress: 1 },
      config: { tension: 170, friction: 26, precision: 0.001 },
      onChange: ({ value }) => {
        const p = Number(value.progress ?? 1);
        for (const [uid, part] of partRegistry) {
          const from = fromMap.get(uid);
          const to = toMap.get(uid);
          if (!from || !to) continue;
          part.meshRef.position.set(
            from.x + (to.x - from.x) * p,
            from.y + (to.y - from.y) * p,
            from.z + (to.z - from.z) * p,
          );
        }
      },
      onRest: () => {
        if (!progress.idle) return;
        for (const [uid, part] of partRegistry) {
          const target = toMap.get(uid);
          if (!target) continue;
          part.meshRef.position.copy(target);
        }
      },
    });
  }, [targetPositions, partRegistry, api, setAnimationSettled]);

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
