import assert from 'node:assert/strict';
import test from 'node:test';

import {
  filterRenderablePoints,
  preparePointCloudRenderAttributes,
  resolvePointCloudColor,
  resolvePointCloudLodStep,
  samplePointCloudByLod
} from '../src/utils/lidarPointCloudRendering.js';

test('filters hidden ground points and weak intensity returns', () => {
  const points = [
    { x: 0, y: 0, z: -1, intensity: 0.8 },
    { x: 1, y: 0, z: -1, intensity: 0.1 },
    { x: 2, y: 0, z: -1, intensity: 0.9 }
  ];

  const filtered = filterRenderablePoints(points, {
    hideGround: true,
    groundIndices: new Set([0]),
    minIntensity: 0.5
  });

  assert.deepEqual(filtered, [points[2]]);
});

test('uses the same lidar point LOD thresholds as the viewer', () => {
  assert.equal(resolvePointCloudLodStep(15001, {
    isSmoothMode: false,
    performanceMode: false,
    distance: 6
  }), 2);
  assert.equal(resolvePointCloudLodStep(5001, {
    isSmoothMode: false,
    performanceMode: true,
    distance: 8
  }), 4);
  assert.equal(resolvePointCloudLodStep(1000, {
    isSmoothMode: true,
    performanceMode: false,
    distance: 8
  }), 5);
});

test('samples points by resolved LOD step', () => {
  const points = Array.from({ length: 7 }, (_, index) => ({ index }));
  assert.deepEqual(samplePointCloudByLod(points, 3), [points[0], points[3], points[6]]);
});

test('resolves lidar point colors for depth and height modes', () => {
  assert.deepEqual(resolvePointCloudColor({ x: 0.5, y: 0, z: 0 }, 'depth'), [0, 0.95, 1]);
  assert.deepEqual(resolvePointCloudColor({ x: 0, y: 0, z: 0.1 }, 'height'), [0.96, 0.26, 0.26]);
  assert.deepEqual(resolvePointCloudColor({ x: 0, y: 0, z: -1 }, 'height'), [0.13, 0.85, 0.35]);
});

test('prepares point cloud geometry attributes for Three.js buffers', () => {
  const result = preparePointCloudRenderAttributes([
    { x: 1, y: 2, z: 3, intensity: 0.25 },
    { x: 4, y: 5, z: -1, intensity: 0.75 }
  ], {
    hideGround: false,
    groundIndices: new Set(),
    minIntensity: 0,
    isSmoothMode: false,
    performanceMode: false,
    distance: 3,
    colorMode: 'height'
  });

  assert.deepEqual(result.positions, [1, 2, 3, 4, 5, -1]);
  assert.deepEqual(result.intensities, [0.25, 0.75]);
  assert.equal(result.colors.length, 6);
  assert.equal(result.renderCount, 2);
  assert.equal(result.lodStep, 1);
});
