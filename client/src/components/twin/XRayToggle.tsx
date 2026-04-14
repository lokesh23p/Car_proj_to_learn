"use client";

import { useSceneStore } from "@/store/sceneStore";

/**
 * XRayToggle — small HUD button that flips `sceneStore.xrayMode`.
 *
 * Lives outside <Canvas>; render it next to the rest of the page chrome.
 * The actual material swap is owned by XRayController inside the scene.
 */
export function XRayToggle() {
  const xrayMode = useSceneStore((s) => s.xrayMode);
  const toggleXrayMode = useSceneStore((s) => s.toggleXrayMode);

  return (
    <button
      type="button"
      onClick={toggleXrayMode}
      className={`rounded-md border px-3 py-2 font-mono text-xs backdrop-blur transition-colors ${
        xrayMode
          ? "border-cyan-500 bg-cyan-500/15 text-cyan-200"
          : "border-neutral-800 bg-neutral-900/80 text-neutral-300 hover:border-neutral-600"
      }`}
      aria-pressed={xrayMode}
    >
      X-ray: {xrayMode ? "ON" : "OFF"}
    </button>
  );
}
