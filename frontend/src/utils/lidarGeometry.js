import * as THREE from 'three';

/**
 * 自适应局部 OBB 三维障碍物表面磁吸算法
 */
export function calculateSnappedSizeAndPos({ axis, initSize, initPos, initYaw, delta, points, calibration }) {
  const snapThreshold = parseFloat(calibration.snap_threshold || 0.25);
  const cosY = Math.cos(initYaw);
  const sinY = Math.sin(initYaw);

  let defaultProj = 0;
  if (axis === 'handle_right' || axis === 'handle_left') {
    defaultProj = delta.dot(new THREE.Vector3(cosY, sinY, 0));
  } else if (axis === 'handle_front' || axis === 'handle_back') {
    defaultProj = delta.dot(new THREE.Vector3(-sinY, cosY, 0));
  } else if (axis === 'handle_top' || axis === 'handle_bottom') {
    defaultProj = delta.dot(new THREE.Vector3(0, 0, 1));
  }

  if (!points || points.length === 0) {
    return { proj: defaultProj, snapped: false };
  }

  const candidates = [];
  const sizeHalfW = initSize.w / 2;
  const sizeHalfH = initSize.h / 2;
  const sizeHalfD = initSize.d / 2;

  for (let i = 0; i < points.length; i++) {
    const pt = points[i];
    const dx = pt.x - initPos.x;
    const dy = pt.y - initPos.y;

    const localX = dx * cosY + dy * sinY;
    const localY = -dx * sinY + dy * cosY;
    const localZ = pt.z - initPos.z;

    // 判定是否落入当前表面的投影截面内
    if (axis === 'handle_right' || axis === 'handle_left') {
      if (Math.abs(localY) <= sizeHalfH + 0.15 && Math.abs(localZ) <= sizeHalfD + 0.15) {
        candidates.push(localX);
      }
    } else if (axis === 'handle_front' || axis === 'handle_back') {
      if (Math.abs(localX) <= sizeHalfW + 0.15 && Math.abs(localZ) <= sizeHalfD + 0.15) {
        candidates.push(localY);
      }
    } else if (axis === 'handle_top' || axis === 'handle_bottom') {
      if (Math.abs(localX) <= sizeHalfW + 0.15 && Math.abs(localY) <= sizeHalfH + 0.15) {
        candidates.push(localZ);
      }
    }
  }

  if (candidates.length === 0) {
    return { proj: defaultProj, snapped: false };
  }

  let targetEdge = 0;
  let found = false;

  if (axis === 'handle_right') {
    const expectedEdge = sizeHalfW + defaultProj;
    const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
    if (nearPoints.length > 0) {
      targetEdge = Math.max(...nearPoints);
      found = true;
    }
  } else if (axis === 'handle_left') {
    const expectedEdge = -sizeHalfW + defaultProj;
    const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
    if (nearPoints.length > 0) {
      targetEdge = Math.min(...nearPoints);
      found = true;
    }
  } else if (axis === 'handle_front') {
    const expectedEdge = sizeHalfH + defaultProj;
    const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
    if (nearPoints.length > 0) {
      targetEdge = Math.max(...nearPoints);
      found = true;
    }
  } else if (axis === 'handle_back') {
    const expectedEdge = -sizeHalfH + defaultProj;
    const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
    if (nearPoints.length > 0) {
      targetEdge = Math.min(...nearPoints);
      found = true;
    }
  } else if (axis === 'handle_top') {
    const expectedEdge = sizeHalfD + defaultProj;
    const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
    if (nearPoints.length > 0) {
      targetEdge = Math.max(...nearPoints);
      found = true;
    }
  } else if (axis === 'handle_bottom') {
    const expectedEdge = -sizeHalfD + defaultProj;
    const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
    if (nearPoints.length > 0) {
      targetEdge = Math.min(...nearPoints);
      found = true;
    }
  }

  if (found) {
    let snappedProj = defaultProj;
    if (axis === 'handle_right') snappedProj = targetEdge - sizeHalfW;
    else if (axis === 'handle_left') snappedProj = -sizeHalfW - targetEdge;
    else if (axis === 'handle_front') snappedProj = targetEdge - sizeHalfH;
    else if (axis === 'handle_back') snappedProj = -sizeHalfH - targetEdge;
    else if (axis === 'handle_top') snappedProj = targetEdge - sizeHalfD;
    else if (axis === 'handle_bottom') snappedProj = -sizeHalfD - targetEdge;

    return { proj: snappedProj, snapped: true };
  }

  return { proj: defaultProj, snapped: false };
}
