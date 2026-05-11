import * as THREE from "three";

const _box = new THREE.Box3();
const _size = new THREE.Vector3();
const _center = new THREE.Vector3();

/**
 * Uniformly scales and centers `root` under `wrapper` without mutating `root`
 * (keeps `partRegistry` / explode local positions valid).
 *
 * Tuned for the circular twin viewport (~74% diameter) + default orbit camera.
 * Keep defaults conservative so front *and* rear extremities stay inside the circular clip.
 */
export function fitVehicleInViewportRing(
  wrapper: THREE.Group,
  root: THREE.Object3D,
  options?: { maxAxis?: number; padding?: number },
): void {
  const maxAxis = options?.maxAxis ?? 1.92;
  const padding = options?.padding ?? 0.74;

  wrapper.scale.setScalar(1);
  wrapper.position.set(0, 0, 0);
  wrapper.updateMatrixWorld(true);

  _box.setFromObject(root);
  if (_box.isEmpty()) return;

  _box.getSize(_size);
  const extent = Math.max(_size.x, _size.y, _size.z, 1e-5);
  const s = (maxAxis / extent) * padding;
  wrapper.scale.setScalar(s);

  wrapper.updateMatrixWorld(true);
  _box.setFromObject(wrapper);
  _box.getCenter(_center);
  wrapper.position.sub(_center);
}
