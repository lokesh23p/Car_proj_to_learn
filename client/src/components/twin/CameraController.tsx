"use client";

import { useEffect, useRef } from "react";
import { useFrame, useThree } from "@react-three/fiber";
import { CameraControls } from "@react-three/drei";
import { Box3, PerspectiveCamera, Vector3 } from "three";

import { useSceneStore } from "@/store/sceneStore";
import { useSessionStore } from "@/store/sessionStore";
import { applyFocusLookAt, computeFocusCameraPosition, focusDirectionFromControls } from "./cameraFocus";
import {
  IDLE_AUTO_ROTATE_RADIANS_PER_FRAME,
  shouldAutoRotateIdleScene,
} from "./idleAutoRotate";

/** Initial overview camera pose — must match the Canvas `camera` prop. */
export const INITIAL_CAMERA_POS: readonly [number, number, number] = [5.85, 3.25, 6.95];
export const INITIAL_LOOK_AT: readonly [number, number, number] = [0, 0.82, 0];

const _initCam  = new Vector3(...INITIAL_CAMERA_POS);
const _initLook = new Vector3(...INITIAL_LOOK_AT);
/** Unit vector from look-at toward camera — preserved when shifting focus target. */
const DEFAULT_DIRECTION = _initCam.clone().sub(_initLook).normalize();
/** Distance kept between camera and the orbit target in focus mode. */
const DEFAULT_DISTANCE  = _initCam.distanceTo(_initLook);

/**
 * CameraController — owns the @react-three/drei CameraControls instance.
 *
 * - Default behaviour: orbit / pan / dolly via mouse, smooth interpolation.
 * - Subscribes to `sceneStore.focusTarget`: on change, shifts the orbit
 *   target to the part's center while keeping the default viewing distance.
 *   Dragging then orbits the camera around that part, not the world origin.
 * - Subscribes to `sceneStore.cameraResetNonce`: on bump, returns to the
 *   initial overview pose and clears focus state.
 * - Listens for `dblclick` on the canvas DOM element as a manual reset gesture.
 */
export function CameraController() {
  const controlsRef = useRef<CameraControls>(null);
  const gl = useThree((s) => s.gl);
  const camera = useThree((s) => s.camera);

  const focusTarget = useSceneStore((s) => s.focusTarget);
  const cameraResetNonce = useSceneStore((s) => s.cameraResetNonce);
  const cameraDollyNonce = useSceneStore((s) => s.cameraDollyNonce);
  const lastCameraDollyDistance = useSceneStore((s) => s.lastCameraDollyDistance);
  const cameraRotateNonce = useSceneStore((s) => s.cameraRotateNonce);
  const lastCameraRotateAzimuth = useSceneStore((s) => s.lastCameraRotateAzimuth);
  const isWorkflowActive = useSessionStore((s) => s.isWorkflowActive);

  useFrame(() => {
    if (!shouldAutoRotateIdleScene({ isWorkflowActive })) return;
    controlsRef.current?.rotate(IDLE_AUTO_ROTATE_RADIANS_PER_FRAME, 0, false);
  });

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
    const focusCenter = box.getCenter(new Vector3());
    const activeCamera =
      camera instanceof PerspectiveCamera
        ? camera
        : new PerspectiveCamera(50, gl.domElement.clientWidth / gl.domElement.clientHeight);
    const focusDirection = focusDirectionFromControls({
      controls,
      fallbackDirection: DEFAULT_DIRECTION,
    });
    const { target, position } = computeFocusCameraPosition({
      box,
      camera: activeCamera,
      direction: focusDirection,
      zoomLevel: focusTarget.zoomLevel,
      maxDistance: DEFAULT_DISTANCE,
    });

    applyFocusLookAt({
      controls,
      position,
      target,
      animate: focusTarget.animate ?? true,
    });
  }, [camera, focusTarget, gl]);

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

  // ── HUD / UI dolly zoom ─────────────────────────────────────────
  useEffect(() => {
    if (cameraDollyNonce === 0) return;
    controlsRef.current?.dolly(lastCameraDollyDistance, true);
  }, [cameraDollyNonce, lastCameraDollyDistance]);

  useEffect(() => {
    if (cameraRotateNonce === 0) return;
    controlsRef.current?.rotate(lastCameraRotateAzimuth, 0, true);
  }, [cameraRotateNonce, lastCameraRotateAzimuth]);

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
