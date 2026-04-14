"use client";

import { useEffect, useRef } from "react";
import { useThree } from "@react-three/fiber";
import { CameraControls } from "@react-three/drei";
import { Box3, PerspectiveCamera, Vector3 } from "three";

import { useSceneStore } from "@/store/sceneStore";

/** Initial overview camera pose — must match the Canvas `camera` prop. */
export const INITIAL_CAMERA_POS: readonly [number, number, number] = [5, 3.5, 6];
export const INITIAL_LOOK_AT: readonly [number, number, number] = [0, 0.5, 0];

/** Padding factor when fitting a part to the viewport. 2.5 ≈ generous breathing room. */
const FIT_PADDING = 2.5;

/**
 * CameraController — owns the @react-three/drei CameraControls instance.
 *
 * - Default behaviour: orbit / pan / dolly via mouse, smooth interpolation.
 * - Subscribes to `sceneStore.focusTarget`: on change, fits the camera to
 *   the target mesh's bounding box from a 3/4 view angle.
 * - Subscribes to `sceneStore.cameraResetNonce`: on bump, returns to the
 *   initial overview pose.
 * - Listens for `dblclick` on the canvas DOM element as a manual reset gesture.
 */
export function CameraController() {
  const controlsRef = useRef<CameraControls>(null);
  const camera = useThree((s) => s.camera);
  const gl = useThree((s) => s.gl);

  const focusTarget = useSceneStore((s) => s.focusTarget);
  const cameraResetNonce = useSceneStore((s) => s.cameraResetNonce);

  // ── focus-target watcher ─────────────────────────────────────────
  useEffect(() => {
    if (!focusTarget) return;
    const controls = controlsRef.current;
    if (!controls) return;

    const part = useSceneStore.getState().partRegistry.get(focusTarget.partUid);
    if (!part) {
      console.warn("[camera] focus target not in registry:", focusTarget.partUid);
      return;
    }

    const box = new Box3().setFromObject(part.meshRef);
    const size = box.getSize(new Vector3());
    const center = box.getCenter(new Vector3());
    const maxDim = Math.max(size.x, size.y, size.z) || 0.1;

    // distance = (maxDim / (2·tan(fov/2))) × padding ÷ zoomLevel
    const persp = camera as PerspectiveCamera;
    const fovRad = ((persp.fov ?? 50) * Math.PI) / 180;
    const zoom = focusTarget.zoomLevel || 1.0;
    const distance = (maxDim / (2 * Math.tan(fovRad / 2))) * FIT_PADDING / zoom;

    // 3/4 view offset: equal x/z, lower y so the camera looks slightly down.
    const offset = new Vector3(distance, distance * 0.7, distance);
    const camPos = center.clone().add(offset);

    controls.setLookAt(
      camPos.x, camPos.y, camPos.z,
      center.x, center.y, center.z,
      focusTarget.animate ?? true,
    );
  }, [focusTarget, camera]);

  // ── reset watcher ────────────────────────────────────────────────
  useEffect(() => {
    if (cameraResetNonce === 0) return; // initial mount — Canvas already placed us here
    const controls = controlsRef.current;
    if (!controls) return;
    controls.setLookAt(
      INITIAL_CAMERA_POS[0], INITIAL_CAMERA_POS[1], INITIAL_CAMERA_POS[2],
      INITIAL_LOOK_AT[0], INITIAL_LOOK_AT[1], INITIAL_LOOK_AT[2],
      true,
    );
  }, [cameraResetNonce]);

  // ── double-click reset (DOM-level, not R3F event) ────────────────
  useEffect(() => {
    const dom = gl.domElement;
    const onDblClick = () => useSceneStore.getState().resetCamera();
    dom.addEventListener("dblclick", onDblClick);
    return () => dom.removeEventListener("dblclick", onDblClick);
  }, [gl]);

  return (
    <CameraControls
      ref={controlsRef}
      makeDefault
      smoothTime={0.5}
      dollySpeed={0.5}
      minDistance={0.5}
      maxDistance={20}
    />
  );
}
