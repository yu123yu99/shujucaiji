const numberFormatter = new Intl.NumberFormat('zh-CN');

const isFiniteNumber = value => Number.isFinite(Number(value));

const formatNumber = value => numberFormatter.format(Number(value));

const formatPercent = value => `${(Number(value) * 100).toFixed(1)}%`;

const formatBytes = value => {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let amount = Number(value);
  let unitIndex = 0;
  while (Math.abs(amount) >= 1024 && unitIndex < units.length - 1) {
    amount /= 1024;
    unitIndex += 1;
  }
  const maximumFractionDigits = Number.isInteger(amount) ? 0 : 1;
  return `${amount.toLocaleString('zh-CN', { maximumFractionDigits })} ${units[unitIndex]}`;
};

const hasAxisBounds = bounds => (
  bounds
  && ['x', 'y', 'z'].every(axis => (
    Array.isArray(bounds[axis])
    && bounds[axis].length === 2
    && bounds[axis].every(isFiniteNumber)
  ))
);

const formatAxisBounds = bounds => (
  `X ${formatNumber(bounds.x[0])} ~ ${formatNumber(bounds.x[1])}`
  + ` / Y ${formatNumber(bounds.y[0])} ~ ${formatNumber(bounds.y[1])}`
  + ` / Z ${formatNumber(bounds.z[0])} ~ ${formatNumber(bounds.z[1])}`
);


export function buildProcessingMetricRows(metrics) {
  if (!metrics || typeof metrics !== 'object') return [];

  const rows = [];
  if (
    isFiniteNumber(metrics.input_sample_rate)
    && isFiniteNumber(metrics.output_sample_rate)
  ) {
    rows.push({
      key: 'sample_rate',
      label: '采样率',
      value: `${numberFormatter.format(metrics.input_sample_rate)} → ${numberFormatter.format(metrics.output_sample_rate)} Hz`
    });
  }
  if (
    isFiniteNumber(metrics.input_channels)
    && isFiniteNumber(metrics.output_channels)
  ) {
    rows.push({
      key: 'channels',
      label: '声道',
      value: `${metrics.input_channels} → ${metrics.output_channels}`
    });
  }

  [
    ['peak_amplitude_ratio', 'peak', '峰值'],
    ['rms_amplitude_ratio', 'rms', 'RMS'],
    ['silent_frame_ratio', 'silence', '静音帧'],
    ['clipped_frame_ratio', 'clipping', '削波帧']
  ].forEach(([field, key, label]) => {
    if (!isFiniteNumber(metrics[field])) return;
    rows.push({
      key,
      label,
      value: formatPercent(metrics[field])
    });
  });

  if (isFiniteNumber(metrics.output_asset_count)) {
    rows.push({
      key: 'output_asset_count',
      label: '生成资产',
      value: `${formatNumber(metrics.output_asset_count)} 个`
    });
  }

  if (
    isFiniteNumber(metrics.input_frame_count)
    && isFiniteNumber(metrics.output_frame_count)
  ) {
    rows.push({
      key: 'frame_count',
      label: '帧数',
      value: `${formatNumber(metrics.input_frame_count)} → ${formatNumber(metrics.output_frame_count)}`
    });
  }
  if (isFiniteNumber(metrics.frame_step)) {
    rows.push({
      key: 'frame_step',
      label: '帧步长',
      value: `每 ${formatNumber(metrics.frame_step)} 帧保留 1 帧`
    });
  }
  if (isFiniteNumber(metrics.frame_reduction_ratio)) {
    rows.push({
      key: 'frame_reduction',
      label: '帧数压缩',
      value: formatPercent(metrics.frame_reduction_ratio)
    });
  }
  if (
    isFiniteNumber(metrics.input_fps)
    && isFiniteNumber(metrics.output_fps)
  ) {
    rows.push({
      key: 'fps',
      label: '帧率',
      value: `${formatNumber(metrics.input_fps)} → ${formatNumber(metrics.output_fps)} FPS`
    });
  }
  if (
    isFiniteNumber(metrics.input_duration_seconds)
    && isFiniteNumber(metrics.output_duration_seconds)
  ) {
    rows.push({
      key: 'duration',
      label: '时长',
      value: `${Number(metrics.input_duration_seconds).toFixed(2)} → ${Number(metrics.output_duration_seconds).toFixed(2)} 秒`
    });
  }
  if (
    isFiniteNumber(metrics.input_width)
    && isFiniteNumber(metrics.input_height)
    && isFiniteNumber(metrics.output_width)
    && isFiniteNumber(metrics.output_height)
  ) {
    rows.push({
      key: 'resolution',
      label: '分辨率',
      value: `${formatNumber(metrics.input_width)} × ${formatNumber(metrics.input_height)} → ${formatNumber(metrics.output_width)} × ${formatNumber(metrics.output_height)}`
    });
  }
  if (
    isFiniteNumber(metrics.input_size_bytes)
    && isFiniteNumber(metrics.output_size_bytes)
  ) {
    rows.push({
      key: 'file_size',
      label: '文件体积',
      value: `${formatBytes(metrics.input_size_bytes)} → ${formatBytes(metrics.output_size_bytes)}`
    });
  }
  if (isFiniteNumber(metrics.compression_ratio)) {
    rows.push({
      key: 'compression_ratio',
      label: '压缩比',
      value: `${Number(metrics.compression_ratio).toFixed(2)}:1`
    });
  }

  if (
    isFiniteNumber(metrics.input_point_count)
    && isFiniteNumber(metrics.output_point_count)
  ) {
    rows.push({
      key: 'point_count',
      label: '点数',
      value: `${numberFormatter.format(metrics.input_point_count)} → ${numberFormatter.format(metrics.output_point_count)}`
    });
  }
  if (isFiniteNumber(metrics.filtered_point_count)) {
    rows.push({
      key: 'filtered_points',
      label: '过滤后点数',
      value: numberFormatter.format(metrics.filtered_point_count)
    });
  }
  if (isFiniteNumber(metrics.point_reduction_ratio)) {
    rows.push({
      key: 'point_reduction',
      label: '点数压缩',
      value: formatPercent(metrics.point_reduction_ratio)
    });
  }
  if (isFiniteNumber(metrics.voxel_size)) {
    rows.push({
      key: 'voxel_size',
      label: '体素',
      value: `${formatNumber(metrics.voxel_size)} m`
    });
  }
  if (hasAxisBounds(metrics.input_bounds)) {
    rows.push({
      key: 'input_bounds',
      label: '输入范围',
      value: formatAxisBounds(metrics.input_bounds)
    });
  }
  if (hasAxisBounds(metrics.output_bounds)) {
    rows.push({
      key: 'output_bounds',
      label: '输出范围',
      value: formatAxisBounds(metrics.output_bounds)
    });
  }
  return rows;
}
