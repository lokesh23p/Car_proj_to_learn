import test from "node:test";
import assert from "node:assert/strict";
import { Box3, PerspectiveCamera, Vector3 } from "three";

import {
  applyFocusLookAt,
  computeFocusCameraPosition,
  focusDirectionFromCamera,
  focusDirectionFromControls,
} from "./cameraFocus.ts";

const direction = new Vector3(1, 0, 0);
const camera = new PerspectiveCamera(50, 16 / 9);

test("frames larger parts from farther away", () => {
  const small = new Box3(new Vector3(-0.5, -0.5, -0.5), new Vector3(0.5, 0.5, 0.5));
  const large = new Box3(new Vector3(-2, -2, -2), new Vector3(2, 2, 2));

  const smallFocus = computeFocusCameraPosition({ box: small, camera, direction, zoomLevel: 1 });
  const largeFocus = computeFocusCameraPosition({ box: large, camera, direction, zoomLevel: 1 });

  assert.equal(smallFocus.target.toArray().join(","), "0,0,0");
  assert.ok(largeFocus.distance > smallFocus.distance);
});

test("uses zoom level to move closer or farther while keeping the same target", () => {
  const box = new Box3(new Vector3(-1, -1, -1), new Vector3(1, 1, 1));

  const wide = computeFocusCameraPosition({ box, camera, direction, zoomLevel: 0.5 });
  const normal = computeFocusCameraPosition({ box, camera, direction, zoomLevel: 1 });
  const close = computeFocusCameraPosition({ box, camera, direction, zoomLevel: 2 });

  assert.deepEqual(wide.target.toArray(), normal.target.toArray());
  assert.deepEqual(close.target.toArray(), normal.target.toArray());
  assert.ok(wide.distance > normal.distance);
  assert.ok(close.distance < normal.distance);
});

test("derives focus direction from the current camera orbit direction", () => {
  const currentCameraPosition = new Vector3(0, 4, -8);
  const currentOrbitTarget = new Vector3(0, 1, 0);
  const fallbackDirection = new Vector3(1, 0, 0);

  const resolved = focusDirectionFromCamera({
    cameraPosition: currentCameraPosition,
    orbitTarget: currentOrbitTarget,
    fallbackDirection,
  });

  assert.ok(resolved.distanceTo(new Vector3(0, 3, -8).normalize()) < 0.000001);
});

test("falls back when current camera direction is invalid", () => {
  const fallbackDirection = new Vector3(1, 0, 0);

  const resolved = focusDirectionFromCamera({
    cameraPosition: new Vector3(0, 1, 0),
    orbitTarget: new Vector3(0, 1, 0),
    fallbackDirection,
  });

  assert.deepEqual(resolved.toArray(), fallbackDirection.toArray());
});

test("can preserve the current view ray to the new focus target", () => {
  const focusTarget = new Vector3(2, 0, 0);
  const currentCameraPosition = new Vector3(2, 3, -6);
  const fallbackDirection = new Vector3(1, 0, 0);

  const resolved = focusDirectionFromCamera({
    cameraPosition: currentCameraPosition,
    orbitTarget: focusTarget,
    fallbackDirection,
  });

  assert.ok(resolved.distanceTo(new Vector3(0, 3, -6).normalize()) < 0.000001);
});

test("animated focus retargets controls without stopping the active transition first", () => {
  const calls: string[] = [];
  const controls = {
    stop: () => calls.push("stop"),
    normalizeRotations: () => {
      calls.push("normalizeRotations");
      return controls;
    },
    setLookAt: (...args: unknown[]) => {
      calls.push(`setLookAt:${args.at(-1)}`);
    },
  };

  applyFocusLookAt({
    controls,
    position: new Vector3(1, 2, 3),
    target: new Vector3(4, 5, 6),
    animate: true,
  });

  assert.deepEqual(calls, ["normalizeRotations", "setLookAt:true"]);
});

test("derives focus direction from camera-controls current orbit state", () => {
  const controls = {
    getPosition: () => new Vector3(0, 4, -8),
    getTarget: () => new Vector3(0, 1, 0),
    setLookAt: () => undefined,
  };

  const resolved = focusDirectionFromControls({
    controls,
    fallbackDirection: new Vector3(1, 0, 0),
  });

  assert.ok(resolved.distanceTo(new Vector3(0, 3, -8).normalize()) < 0.000001);
});
