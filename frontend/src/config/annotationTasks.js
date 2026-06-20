export const TASK_TYPE = {
  CLASSIFICATION: 'classification',
  DETECTION: 'detection',
  SEGMENTATION: 'segmentation',
  LIDAR_3D: '3d_lidar'
};

export const DEFAULT_ANNOTATION_LABEL = 'target';

export const ANNOTATION_TASKS = [
  {
    value: TASK_TYPE.CLASSIFICATION,
    shortLabel: '分类',
    displayName: '图像分类',
    trainingPrepLabel: '分类数据包',
    trainingPrepDescription: '自动提取数据库中所有已标注“图像分类”数据，检查标签映射并固化为可交付训练数据包。',
    supportsTrainingPrep: true,
    labelInputLabel: '输入分类标签',
    labelPlaceholder: '例如: sample_type',
    canvasHint: '输入当前样本的分类标签，然后保存标注'
  },
  {
    value: TASK_TYPE.DETECTION,
    shortLabel: '检测',
    displayName: '目标检测',
    trainingPrepLabel: '检测数据包',
    trainingPrepDescription: '自动拉取数据库中已标注的检测框，组装为标准检测训练集并固化为可追溯交付版本。',
    supportsTrainingPrep: true,
    sidebarInstruction: '矩形框标定：在图像上拖拽鼠标绘制检测框。',
    promptMessage: '请输入该框的标注标签名称 (例如: object, defect):',
    canvasHint: '鼠标左键拖拽框选；滚轮缩放，鼠标右键按下拖拽平移画布'
  },
  {
    value: TASK_TYPE.SEGMENTATION,
    shortLabel: '分割',
    displayName: '实例分割',
    trainingPrepLabel: '分割数据包',
    trainingPrepDescription: '自动提取多边形实例分割标注，格式化为实例分割训练集并固化为可交付训练输入。',
    supportsTrainingPrep: true,
    promptMessage: '请输入多边形区域的目标标签 (例如: object, region):',
    canvasHint: '鼠标左击连续描点，Enter 闭合；滚轮缩放，鼠标右键按下拖拽平移画布'
  },
  {
    value: TASK_TYPE.LIDAR_3D,
    shortLabel: '3D LIDAR',
    displayName: '3D 点云联合标定',
    supportsTrainingPrep: false,
    labelInputLabel: '3D 类别标签',
    labelPlaceholder: '例如: object',
    canvasHint: '按住 Alt 键左击图片任一点，3D BBox 将自动向地面反投影重定位到该点'
  }
];

export const ANNOTATION_PROMPT_COPY = {
  [TASK_TYPE.DETECTION]: ANNOTATION_TASKS.find((task) => task.value === TASK_TYPE.DETECTION).promptMessage,
  [TASK_TYPE.SEGMENTATION]: ANNOTATION_TASKS.find((task) => task.value === TASK_TYPE.SEGMENTATION).promptMessage
};

export function getAnnotationTaskConfig(taskType) {
  return ANNOTATION_TASKS.find((task) => task.value === taskType)
    ?? ANNOTATION_TASKS.find((task) => task.value === TASK_TYPE.CLASSIFICATION);
}
