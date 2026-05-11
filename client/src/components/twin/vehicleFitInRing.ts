import * as THREE from "three";

const _box = new THREE.Box3();
const _size = new THREE.Vector3();
const _center = new THREE.Vector3();

/**
 * Uniformly scales and centers `root` under `wrapper` without mutating `root`
 * (keeps `partRegistry` / explode local positions valid).
 *
 * Tuned for the twin viewport + default orbit camera (full-bleed canvas; still safe for orbit).
 */
export function fitVehicleInViewportRing(
  wrapper: THREE.Group,
  root: THREE.Object3D,
  options?: { maxAxis?: number; padding?: number },
): void {
  const maxAxis = options?.maxAxis ?? 2.02;
  const padding = options?.padding ?? 0.88;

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
