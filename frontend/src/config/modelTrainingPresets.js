import { TASK_TYPE } from './annotationTasks';

export const DEFAULT_FINE_TUNE_LABEL_MAP_ROWS = Object.freeze([
  { name: 'class_a', id: 0 },
  { name: 'class_b', id: 1 }
]);

export const FINE_TUNE_MODEL_PRESETS = Object.freeze({
  [TASK_TYPE.CLASSIFICATION]: {
    defaultModelPath: '',
    defaultBackbone: 'resnet50',
    backboneOptions: [
      { value: 'resnet50', label: 'ResNet-50' },
      { value: 'resnet18', label: 'ResNet-18' },
      { value: 'mobilenet_v3', label: 'MobileNet V3' }
    ]
  },
  [TASK_TYPE.DETECTION]: {
    defaultModelPath: '',
    defaultBackbone: 'yolov8',
    backboneOptions: [
      { value: 'yolov8', label: '轻量检测骨架' },
      { value: 'yolov8s', label: '标准检测骨架' }
    ]
  },
  [TASK_TYPE.SEGMENTATION]: {
    defaultModelPath: '',
    defaultBackbone: 'yolov8-seg',
    backboneOptions: [
      { value: 'yolov8-seg', label: '轻量分割骨架' },
      { value: 'yolov8s-seg', label: '标准分割骨架' }
    ]
  }
});

export function mergeFineTuneModelPresets(roleMetadata) {
  const rolePresets = roleMetadata?.fine_tuning || {};

  return Object.freeze(Object.fromEntries(
    Object.entries(FINE_TUNE_MODEL_PRESETS).map(([taskType, preset]) => {
      const role = rolePresets[taskType];
      return [taskType, {
        ...preset,
        defaultModelPath: role?.model_path || preset.defaultModelPath,
        defaultBackbone: role?.backbone || preset.defaultBackbone
      }];
    })
  ));
}
