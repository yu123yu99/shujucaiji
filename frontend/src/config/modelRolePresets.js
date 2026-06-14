export const MODEL_SOURCE = Object.freeze({
  API: 'api',
  ONNX: 'onnx',
  PYTORCH: 'pytorch'
});

export const API_PROVIDER = Object.freeze({
  DOMESTIC: 'domestic',
  OPENAI: 'openai',
  CLAUDE: 'claude'
});

export const DEFAULT_LABELER_AI_MODEL_ROLE = Object.freeze({
  modelSource: MODEL_SOURCE.API,
  modelPath: '',
  backbone: 'resnet50',
  apiProvider: API_PROVIDER.DOMESTIC
});

export const DEFAULT_QUANTIZATION_MODEL_ROLE = Object.freeze({
  modelSource: MODEL_SOURCE.ONNX,
  modelPath: '',
  taskType: 'detection'
});
