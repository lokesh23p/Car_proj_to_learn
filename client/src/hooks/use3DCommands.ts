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
  const setFocus = useSceneStore((s) => s.setFocus);
  const setExplode = useSceneStore((s) => s.setExplode);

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
        setFocus({ partUid: part_uid, zoomLevel: zoom_level, animate });
        break;
      }
      case "explode_to_part": {
        const { up_to_step } = cmd.params;
        // Map step index to a 0..1 explode amount; tune per disassembly_sequences.json
        setExplode(Math.min(1, up_to_step / 10), up_to_step);
        break;
      }
      case "clear_highlights": {
        clearHighlights();
        break;
      }
    }
  }, [queue, consume, applyHighlights, clearHighlights, setFocus, setExplode]);
}
