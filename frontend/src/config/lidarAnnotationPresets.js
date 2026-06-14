export const LIDAR_3D_DEFAULT_PRESET_KEY = 'object';

export const LIDAR_3D_CUSTOM_PRESET_KEY = 'custom';

export const LIDAR_3D_SIZE_PRESETS = [
  {
    key: 'object',
    label: '通用目标',
    hint: '默认中等目标尺寸',
    size: { w: 1.2, h: 2.2, d: 1.5 },
    aliases: ['target', 'unknown']
  },
  {
    key: 'person',
    label: '人员/细长目标',
    hint: '适合行人、作业人员等细长目标',
    size: { w: 0.6, h: 1.7, d: 0.8 },
    aliases: ['human', 'pedestrian']
  },
  {
    key: 'vehicle',
    label: '车辆/移动装备',
    hint: '适合车辆、移动设备等较长目标',
    size: { w: 1.8, h: 1.6, d: 4.0 },
    aliases: ['car', 'truck', 'mobile-equipment']
  },
  {
    key: 'cycle',
    label: '骑行/窄长目标',
    hint: '适合骑行目标、窄长设备等',
    size: { w: 0.6, h: 1.7, d: 1.6 },
    aliases: ['cyclist', 'bike']
  },
  {
    key: 'package',
    label: '包裹/箱体',
    hint: '适合箱体、包裹、容器等规则目标',
    size: { w: 0.8, h: 0.8, d: 0.8 },
    aliases: ['box', 'parcel', 'container']
  },
  {
    key: 'equipment',
    label: '设备/机械',
    hint: '适合固定设备、机械部件等目标',
    size: { w: 1.4, h: 1.4, d: 1.4 },
    aliases: ['device', 'machine', 'fixture']
  }
];

const normalizePresetKey = (value) => String(value || '').trim().toLowerCase();

const cloneSize = (size) => ({ w: size.w, h: size.h, d: size.d });

export function getLidarPresetByKey(key) {
  const normalizedKey = normalizePresetKey(key);
  return LIDAR_3D_SIZE_PRESETS.find((preset) => preset.key === normalizedKey) ?? null;
}

export function getLidarAnnotationSize(labelOrPresetKey) {
  const normalizedValue = normalizePresetKey(labelOrPresetKey);
  const preset = LIDAR_3D_SIZE_PRESETS.find((candidate) => (
    candidate.key === normalizedValue || candidate.aliases?.includes(normalizedValue)
  )) ?? getLidarPresetByKey(LIDAR_3D_DEFAULT_PRESET_KEY);

  return cloneSize(preset.size);
}

export function findLidarPresetKeyBySize(size) {
  if (!size) return LIDAR_3D_DEFAULT_PRESET_KEY;

  const matchedPreset = LIDAR_3D_SIZE_PRESETS.find((preset) => (
    Math.abs(preset.size.w - size.w) < 0.001
    && Math.abs(preset.size.h - size.h) < 0.001
    && Math.abs(preset.size.d - size.d) < 0.001
  ));

  return matchedPreset?.key ?? LIDAR_3D_CUSTOM_PRESET_KEY;
}
