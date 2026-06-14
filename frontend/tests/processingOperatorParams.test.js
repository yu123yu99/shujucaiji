import assert from 'node:assert/strict';
import test from 'node:test';

import { buildProcessingOperatorParams } from '../src/components/processor/buildProcessingOperatorParams.js';

const baseValues = {
  kernelSize: '5',
  gaussianSigma: '1.4',
  binarizationThreshold: '128',
  binarizationType: 'THRESH_BINARY_INV',
  cannyThreshold1: '80',
  cannyThreshold2: '160',
  resizeWidth: '800',
  resizeHeight: '600',
  perspectiveSrcPoints: '[[0,0],[1,0],[1,1],[0,1]]',
  perspectiveWidth: '1024',
  perspectiveHeight: '768'
};

test('buildProcessingOperatorParams maps common image operators to backend params', () => {
  assert.deepEqual(buildProcessingOperatorParams('mean_filter', baseValues), {
    params: { kernel_size: 5 }
  });

  assert.deepEqual(buildProcessingOperatorParams('gaussian_blur', baseValues), {
    params: {
      kernel_size: 5,
      sigma: 1.4
    }
  });

  assert.deepEqual(buildProcessingOperatorParams('binarization', baseValues), {
    params: {
      threshold: 128,
      binarization_type: 'THRESH_BINARY_INV'
    }
  });

  assert.deepEqual(buildProcessingOperatorParams('resize', baseValues), {
    params: {
      width: 800,
      height: 600
    }
  });
});

test('buildProcessingOperatorParams parses perspective correction points', () => {
  assert.deepEqual(buildProcessingOperatorParams('perspective_transform', baseValues), {
    params: {
      src_points: [[0, 0], [1, 0], [1, 1], [0, 1]],
      width: 1024,
      height: 768
    }
  });
});

test('buildProcessingOperatorParams reports invalid perspective point JSON', () => {
  const result = buildProcessingOperatorParams('perspective_transform', {
    ...baseValues,
    perspectiveSrcPoints: 'not-json'
  });

  assert.deepEqual(result, {
    error: '透视校正顶点解析失败，必须为合法的 JSON 二维坐标数组！'
  });
});

test('buildProcessingOperatorParams returns empty params for unknown or stateless operators', () => {
  assert.deepEqual(buildProcessingOperatorParams('histogram_equalization', baseValues), {
    params: {}
  });

  assert.deepEqual(buildProcessingOperatorParams('unknown_operator', baseValues), {
    params: {}
  });
});

