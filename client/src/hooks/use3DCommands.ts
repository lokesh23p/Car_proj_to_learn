"use client";

import { useEffect } from "react";
import { useSceneStore } from "@/store/sceneStore";

/**
 * use3DCommands — drains the sceneStore command queue and applies each
 * command to scene state. Mount once inside <Canvas> (so future hooks like
 * useFrame/useThree stay legal) via a render-null component.
 */
export function use3DCommands(): void {
  const queue = useSceneStore((s) => s.commandQueue);
  const consume = useSceneStore((s) => s.consumeCommand);
  const applyHighlights = useSceneStore((s) => s.applyHighlights);
  const clearHighlights = useSceneStore((s) => s.clearHighlights);
  const focusPart = useSceneStore((s) => s.focusPart);
  const setExplodedStep = useSceneStore((s) => s.setExplodedStep);
  const applyRulOverlay = useSceneStore((s) => s.applyRulOverlay);

  useEffect(() => {
    if (queue.length === 0) return;
    const cmd = consume();
    if (!cmd) return;

    switch (cmd.method) {
      case "highlight_parts": {
        const { part_uids, severity, pulse_speed } = cmd.params;
        applyHighlights(part_uids, severity, pulse_speed);
        break;
      }
      case "focus_part": {
        const { part_uid, zoom_level, animate } = cmd.params;
        focusPart(part_uid, zoom_level, animate);
        break;
      }
      case "explode_to_part": {
        const { up_to_step } = cmd.params;
        setExplodedStep(up_to_step > 0 ? up_to_step : null);
        break;
      }
      case "clear_highlights": {
        clearHighlights();
        break;
      }
      case "show_rul_overlay": {
        applyRulOverlay(cmd.params.estimates);
        break;
      }
    }
  }, [
    queue,
    consume,
    applyHighlights,
    clearHighlights,
    focusPart,
    setExplodedStep,
    applyRulOverlay,
  ]);
}
