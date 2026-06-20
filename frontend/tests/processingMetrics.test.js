import assert from 'node:assert/strict';
import test from 'node:test';


test('formats WAV normalization metrics for the processing result panel', async () => {
  const { buildProcessingMetricRows } = await import(
    '../src/utils/processingMetrics.js'
  );

  assert.deepEqual(
    buildProcessingMetricRows({
      input_sample_rate: 8000,
      output_sample_rate: 16000,
      input_channels: 2,
      output_channels: 1,
      peak_amplitude_ratio: 0.5,
      rms_amplitude_ratio: 0.25,
      silent_frame_ratio: 0.125,
      clipped_frame_ratio: 0.01
    }),
    [
      { key: 'sample_rate', label: '采样率', value: '8,000 → 16,000 Hz' },
      { key: 'channels', label: '声道', value: '2 → 1' },
      { key: 'peak', label: '峰值', value: '50.0%' },
      { key: 'rms', label: 'RMS', value: '25.0%' },
      { key: 'silence', label: '静音帧', value: '12.5%' },
      { key: 'clipping', label: '削波帧', value: '1.0%' }
    ]
  );
});


test('formats multi-output processing asset counts for the result panel', async () => {
  const { buildProcessingMetricRows } = await import(
    '../src/utils/processingMetrics.js'
  );

  assert.deepEqual(
    buildProcessingMetricRows({
      output_asset_count: 3,
      input_frame_count: 9,
      output_frame_count: 3
    }).slice(0, 2),
    [
      { key: 'output_asset_count', label: '生成资产', value: '3 个' },
      { key: 'frame_count', label: '帧数', value: '9 → 3' }
    ]
  );
});


test('omits processing metrics that are unavailable', async () => {
  const { buildProcessingMetricRows } = await import(
    '../src/utils/processingMetrics.js'
  );

  assert.deepEqual(buildProcessingMetricRows({ output_size_bytes: 128 }), []);
  assert.deepEqual(buildProcessingMetricRows(null), []);
});


test('formats pointcloud normalization metrics for the processing result panel', async () => {
  const { buildProcessingMetricRows } = await import(
    '../src/utils/processingMetrics.js'
  );

  assert.deepEqual(
    buildProcessingMetricRows({
      input_point_count: 4,
      filtered_point_count: 3,
      output_point_count: 2,
      point_reduction_ratio: 0.5,
      voxel_size: 0.5,
      input_bounds: {
        x: [0.01, 9.0],
        y: [0, 0.02],
        z: [0, 0]
      },
      output_bounds: {
        x: [0.015, 1.2],
        y: [0, 0.015],
        z: [0, 0]
      }
    }),
    [
      { key: 'point_count', label: '点数', value: '4 → 2' },
      { key: 'filtered_points', label: '过滤后点数', value: '3' },
      { key: 'point_reduction', label: '点数压缩', value: '50.0%' },
      { key: 'voxel_size', label: '体素', value: '0.5 m' },
      { key: 'input_bounds', label: '输入范围', value: 'X 0.01 ~ 9 / Y 0 ~ 0.02 / Z 0 ~ 0' },
      { key: 'output_bounds', label: '输出范围', value: 'X 0.015 ~ 1.2 / Y 0 ~ 0.015 / Z 0 ~ 0' }
    ]
  );
});


test('formats video normalization metrics for the processing result panel', async () => {
  const { buildProcessingMetricRows } = await import(
    '../src/utils/processingMetrics.js'
  );

  assert.deepEqual(
    buildProcessingMetricRows({
      input_frame_count: 8,
      output_frame_count: 4,
      frame_reduction_ratio: 0.5,
      frame_step: 2,
      input_fps: 8,
      output_fps: 4,
      input_duration_seconds: 1,
      output_duration_seconds: 1,
      input_width: 64,
      input_height: 48,
      output_width: 64,
      output_height: 48,
      input_size_bytes: 12288,
      output_size_bytes: 6144,
      compression_ratio: 2
    }),
    [
      { key: 'frame_count', label: '帧数', value: '8 → 4' },
      { key: 'frame_step', label: '帧步长', value: '每 2 帧保留 1 帧' },
      { key: 'frame_reduction', label: '帧数压缩', value: '50.0%' },
      { key: 'fps', label: '帧率', value: '8 → 4 FPS' },
      { key: 'duration', label: '时长', value: '1.00 → 1.00 秒' },
      { key: 'resolution', label: '分辨率', value: '64 × 48 → 64 × 48' },
      { key: 'file_size', label: '文件体积', value: '12 KB → 6 KB' },
      { key: 'compression_ratio', label: '压缩比', value: '2.00:1' }
    ]
  );
});
