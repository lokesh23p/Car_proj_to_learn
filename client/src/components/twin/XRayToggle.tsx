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
  const setXrayMode = useSceneStore((s) => s.setXrayMode);

  return (
    <button
      type="button"
      onClick={() => setXrayMode(true)}
      className={`rounded-md border px-3 py-2 font-mono text-xs backdrop-blur transition-colors ${
        xrayMode
          ? "border-[#A8D8FF] bg-[#A8D8FF]/20 font-semibold text-[#A8D8FF]"
          : "border-neutral-800 bg-neutral-900/80 text-neutral-300 hover:border-neutral-600"
      }`}
      aria-pressed={xrayMode}
      title="X-ray is kept ON"
    >
      X-ray: ON
    </button>
  );
}
