import { ANNOTATION_TASKS } from './annotationTasks';

export const GENERIC_TRAINING_PREPARATION_TASK = 'generic';
export const GENERIC_TRAINING_PREPARATION_EXPORT_FORMAT = 'manifest';
export const DEFAULT_TRAINING_PREPARATION_TASK = GENERIC_TRAINING_PREPARATION_TASK;

const GENERIC_TASK = {
  value: GENERIC_TRAINING_PREPARATION_TASK,
  trainingPrepLabel: '通用数据包',
  trainingPrepDescription: '按工作空间汇总任意模态资产及其最新标注，检查 Manifest 固化与外部训练交付条件。',
  requiresLabelMap: false
};

export const TRAINING_PREP_TASKS = [
  GENERIC_TASK,
  ...ANNOTATION_TASKS
    .filter((task) => task.supportsTrainingPrep)
    .map((task) => ({ ...task, requiresLabelMap: true }))
];

export function getTrainingPreparationTaskConfig(taskType) {
  return TRAINING_PREP_TASKS.find((task) => task.value === taskType) ?? GENERIC_TASK;
}
