import assert from 'node:assert/strict';
import test from 'node:test';

import {
  canvasPointToNormalizedImagePoint,
  canvasRectToNormalizedBox,
  getCanvasViewportPoint,
  getImageFitTransform,
  normalizedToCanvasPoint
} from '../src/components/labeler/canvasTransforms.js';
import { buildAnnotationStaticKey } from '../src/components/labeler/canvasCacheKey.js';

test('computes contain-fit image transform for the labeler canvas', () => {
  const transform = getImageFitTransform(
    { width: 800, height: 600 },
    { naturalWidth: 1600, naturalHeight: 800 }
  );

  assert.deepEqual(transform, {
    scale: 0.5,
    xOffset: 0,
    yOffset: 100,
    imageWidth: 1600,
    imageHeight: 800,
    renderedWidth: 800,
    renderedHeight: 400
  });
});

test('round-trips normalized label points through canvas space', () => {
  const transform = getImageFitTransform(
    { width: 800, height: 600 },
    { naturalWidth: 1600, naturalHeight: 800 }
  );

  const canvasPoint = normalizedToCanvasPoint(0.25, 0.5, transform);
  assert.deepEqual(canvasPoint, { x: 200, y: 300 });

  const normalizedPoint = canvasPointToNormalizedImagePoint(canvasPoint, transform);
  assert.deepEqual(normalizedPoint, { x: 0.25, y: 0.5 });
});

test('converts viewport coordinates back into unzoomed canvas coordinates', () => {
  const point = getCanvasViewportPoint({
    x: 450,
    y: 260,
    canvasWidth: 800,
    canvasHeight: 600,
    zoom: 2,
    panOffset: { x: 50, y: -40 }
  });

  assert.deepEqual(point, { x: 400, y: 300 });
});

test('normalizes drawn canvas rectangles as backend bbox order', () => {
  const transform = getImageFitTransform(
    { width: 800, height: 600 },
    { naturalWidth: 1600, naturalHeight: 800 }
  );

  const box = canvasRectToNormalizedBox(
    { x: 600, y: 500 },
    { x: 200, y: 300 },
    transform
  );

  assert.deepEqual(box, [0.5, 0.25, 1.0, 0.75]);
});

test('builds static canvas cache keys from annotation content', () => {
  const first = buildAnnotationStaticKey([
    { label: 'object', box: [0.1, 0.2, 0.3, 0.4], polygon: null, is_ai: false, confidence: 1 }
  ]);
  const second = buildAnnotationStaticKey([
    { label: 'object', box: [0.2, 0.2, 0.3, 0.4], polygon: null, is_ai: false, confidence: 1 }
  ]);

  assert.notEqual(first, second);
  assert.equal(first, buildAnnotationStaticKey([
    { label: 'object', box: [0.1, 0.2, 0.3, 0.4], polygon: null, is_ai: false, confidence: 1 }
  ]));
});
