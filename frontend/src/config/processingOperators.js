export const DEFAULT_PROCESSING_OPERATOR = 'mean_filter';

export const PROCESSING_OPERATOR_GROUPS = [
  {
    key: 'denoise',
    label: '基础增强',
    operators: [
      { type: 'mean_filter', label: '均值滤波', optionLabel: '均值滤波 (Mean Filter)' },
      { type: 'median_filter', label: '中值滤波', optionLabel: '中值滤波 (Median Filter)' },
      { type: 'gaussian_blur', label: '高斯滤波', optionLabel: '高斯滤波 (Gaussian Blur)' },
      { type: 'histogram_equalization', label: '直方图均衡化', optionLabel: '直方图均衡化' },
      { type: 'resize', label: '尺寸缩放', optionLabel: '尺寸缩放 (Resize Image)' }
    ]
  },
  {
    key: 'threshold_edges',
    label: '阈值与边缘',
    operators: [
      { type: 'binarization', label: '图像二值化', optionLabel: '图像二值化 (Binarization)' },
      { type: 'canny_edge', label: 'Canny 边缘检测', optionLabel: 'Canny 边缘检测 (Canny Edge)' },
      { type: 'hough_circles', label: '霍夫圆特征提取', optionLabel: '霍夫圆特征提取 (Hough Circles)' }
    ]
  },
  {
    key: 'segmentation',
    label: '分割与结构',
    operators: [
      { type: 'grabcut', label: 'GrabCut 前景分割', optionLabel: 'GrabCut 前景分割 (Segmentation)' },
      { type: 'polygon_segmentation', label: '轮廓多边形分割', optionLabel: '轮廓多边形分割 (Polygon Segmentation)' },
      { type: 'perspective_transform', label: '透视仿射变换校正', optionLabel: '透视仿射变换校正 (Perspective Transform)' }
    ]
  },
  {
    key: 'quality_cleanup',
    label: '质量清洗',
    operators: [
      { type: 'blur_detection', label: '模糊度检测清洗', optionLabel: '模糊度检测清洗 (Blur Detection)' },
      { type: 'duplicate_detection', label: '感知哈希排重', optionLabel: '感知哈希排重 (Duplicate Filter)' },
      { type: 'reflection_removal', label: '自适应图像反光消除', optionLabel: '自适应图像反光消除 (Reflection Removal)' }
    ]
  },
  {
    key: 'domain_adaptation',
    label: '域适配',
    operators: [
      { type: 'dehazing', label: '暗通道图像去雾', optionLabel: '暗通道图像去雾 (Dehaze)' },
      { type: 'histogram_matching', label: '直方图规定化', optionLabel: '直方图规定化 (Histogram Matching)' },
      { type: 'super_resolution', label: '超分辨率重建', optionLabel: '超分辨率重建 (Super Resolution)' },
      { type: 'ocr_enhance', label: 'OCR 文字高对比增强', optionLabel: 'OCR 文字高对比增强 (Text OCR Enhance)' }
    ]
  }
];

export const PROCESSING_OPERATORS = PROCESSING_OPERATOR_GROUPS.flatMap((group) => (
  group.operators.map((operator) => ({ ...operator, group: group.key, groupLabel: group.label }))
));

export function getProcessingOperatorConfig(type) {
  return PROCESSING_OPERATORS.find((operator) => operator.type === type) ?? null;
}

export function getProcessingOperatorLabel(type) {
  return getProcessingOperatorConfig(type)?.label ?? type;
}
