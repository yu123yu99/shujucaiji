export const DATASET_EXPORT_FORMATS = [
  { key: 'manifest', label: '通用 Manifest' },
  { key: 'coco', label: 'COCO' },
  { key: 'yolo', label: 'YOLO' },
  { key: 'imagenet', label: 'ImageNet' },
  { key: 'llava', label: 'LLaVA 多模态' },
  { key: 'sharegpt', label: 'ShareGPT 多模态' },
  { key: 'webdataset', label: 'WebDataset' }
];

export const DATASET_EXPORT_READINESS_FORMATS = DATASET_EXPORT_FORMATS.map(({ key }) => key);

export const DEFAULT_DATASET_VERSION_EXPORT_FORMAT = 'yolo';
