import { Box3, PerspectiveCamera, Vector3 } from "three";

const DEFAULT_PADDING = 1.35;
const MIN_ZOOM_LEVEL = 0.25;
const MAX_ZOOM_LEVEL = 2;
const MIN_FOCUS_DISTANCE = 2;
const MAX_FOCUS_DISTANCE = 20;

interface ComputeFocusCameraPositionArgs {
  box: Box3;
  camera: PerspectiveCamera;
  direction: Vector3;
  zoomLevel: number;
  padding?: number;
  minDistance?: number;
  maxDistance?: number;
}

export interface FocusCameraPosition {
  target: Vector3;
  position: Vector3;
  distance: number;
}

interface FocusLookAtControls {
  stop?: () => void;
  getPosition?: (out: Vector3, receiveEndValue?: boolean) => Vector3;
  getTarget?: (out: Vector3, receiveEndValue?: boolean) => Vector3;
  normalizeRotations?: () => FocusLookAtControls;
  setLookAt: (
    positionX: number,
    positionY: number,
    positionZ: number,
    targetX: number,
    targetY: number,
    targetZ: number,
    enableTransition?: boolean,
  ) => unknown;
}

interface ApplyFocusLookAtArgs {
  controls: FocusLookAtControls;
  position: Vector3;
  target: Vector3;
  animate?: boolean;
}

interface FocusDirectionFromCameraArgs {
  cameraPosition: Vector3;
  orbitTarget: Vector3;
  fallbackDirection: Vector3;
}

interface FocusDirectionFromControlsArgs {
  controls: FocusLookAtControls;
  fallbackDirection: Vector3;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

export function focusDirectionFromCamera({
  cameraPosition,
  orbitTarget,
  fallbackDirection,
}: FocusDirectionFromCameraArgs): Vector3 {
  const currentDirection = cameraPosition.clone().sub(orbitTarget);
  if (currentDirection.lengthSq() > 0.000001) {
    return currentDirection.normalize();
  }
  return fallbackDirection.lengthSq() > 0
    ? fallbackDirection.clone().normalize()
    : new Vector3(1, 0, 0);
}

export function computeFocusCameraPosition({
  box,
  camera,
  direction,
  zoomLevel,
  padding = DEFAULT_PADDING,
  minDistance = MIN_FOCUS_DISTANCE,
  maxDistance = MAX_FOCUS_DISTANCE,
}: ComputeFocusCameraPositionArgs): FocusCameraPosition {
  const target = box.getCenter(new Vector3());
  const size = box.getSize(new Vector3());
  const safeZoom = clamp(Number.isFinite(zoomLevel) ? zoomLevel : 1, MIN_ZOOM_LEVEL, MAX_ZOOM_LEVEL);

  const verticalFov = (camera.fov * Math.PI) / 180;
  const horizontalFov = 2 * Math.atan(Math.tan(verticalFov / 2) * camera.aspect);
  const verticalDistance = size.y / 2 / Math.tan(verticalFov / 2);
  const horizontalDistance = size.x / 2 / Math.tan(horizontalFov / 2);
  const depthDistance = size.z;
  const fittedDistance = Math.max(verticalDistance, horizontalDistance, depthDistance) * padding;
  const distance = clamp(fittedDistance / safeZoom, minDistance, maxDistance);
  const safeDirection = direction.lengthSq() > 0 ? direction.clone().normalize() : new Vector3(1, 0, 0);

  return {
    target,
    position: target.clone().addScaledVector(safeDirection, distance),
    distance,
  };
}

export function focusDirectionFromControls({
  controls,
  fallbackDirection,
}: FocusDirectionFromControlsArgs): Vector3 {
  if (controls.getPosition && controls.getTarget) {
    const controlsPosition = controls.getPosition(new Vector3(), true);
    const controlsTarget = controls.getTarget(new Vector3(), true);
    return focusDirectionFromCamera({
      cameraPosition: controlsPosition,
      orbitTarget: controlsTarget,
      fallbackDirection,
    });
  }

  return fallbackDirection.lengthSq() > 0
    ? fallbackDirection.clone().normalize()
    : new Vector3(1, 0, 0);
}

export function applyFocusLookAt({
  controls,
  position,
  target,
  animate = true,
}: ApplyFocusLookAtArgs): unknown {
  const controlsForLookAt = controls.normalizeRotations
    ? controls.normalizeRotations()
    : controls;
  return controlsForLookAt.setLookAt(
    position.x,
    position.y,
    position.z,
    target.x,
    target.y,
    target.z,
    animate,
  );
}
