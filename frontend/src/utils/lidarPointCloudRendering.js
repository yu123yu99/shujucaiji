const SMOOTH_MODE_POINTS_LIMIT = 3500;
const PERFORMANCE_MODE_POINTS_LIMIT = 5000;
const DEFAULT_POINTS_LIMIT = 15000;
const FAR_DISTANCE_THRESHOLD = 7.0;

export function filterRenderablePoints(points, { hideGround, groundIndices, minIntensity }) {
  return points.filter((point, index) => {
    if (hideGround && groundIndices.has(index)) return false;
    if (point.intensity !== undefined && point.intensity < minIntensity) return false;
    return true;
  });
}

export function resolvePointCloudLodStep(pointCount, { isSmoothMode, performanceMode, distance }) {
  let lodStep = 1;
  const basePointsLimit = isSmoothMode
    ? SMOOTH_MODE_POINTS_LIMIT
    : (performanceMode ? PERFORMANCE_MODE_POINTS_LIMIT : DEFAULT_POINTS_LIMIT);

  if (pointCount > basePointsLimit) {
    lodStep = Math.ceil(pointCount / basePointsLimit);
  }

  if (distance > FAR_DISTANCE_THRESHOLD) {
    lodStep = Math.max(lodStep, isSmoothMode ? 5 : (performanceMode ? 4 : 2));
  }

  return lodStep;
}

export function samplePointCloudByLod(points, lodStep) {
  return lodStep === 1
    ? points
    : points.filter((_, index) => index % lodStep === 0);
}

export function resolvePointCloudColor(point, colorMode) {
  if (colorMode === 'depth') {
    const distance = Math.hypot(point.x, point.y, point.z);
    const t = Math.min(1.0, Math.max(0.0, (distance - 0.5) / 5.5));
    return [0.68 * t, 0.95 * (1 - t), 1.0];
  }

  if (point.z > 0.0) {
    return [0.96, 0.26, 0.26];
  }
  if (point.z > -0.8) {
    return [0.98, 0.8, 0.08];
  }
  if (point.z > -1.4) {
    return [0.13, 0.85, 0.35];
  }
  return [0.0, 0.75, 0.95];
}

export function preparePointCloudRenderAttributes(points, options) {
  const renderPoints = filterRenderablePoints(points, options);
  const lodStep = resolvePointCloudLodStep(renderPoints.length, options);
  const lodRenderPoints = samplePointCloudByLod(renderPoints, lodStep);
  const positions = [];
  const colors = [];
  const intensities = [];

  for (const point of lodRenderPoints) {
    positions.push(point.x, point.y, point.z);
    colors.push(...resolvePointCloudColor(point, options.colorMode));
    intensities.push(point.intensity !== undefined ? point.intensity : 1.0);
  }

  return {
    positions,
    colors,
    intensities,
    lodStep,
    renderCount: lodRenderPoints.length
  };
}
