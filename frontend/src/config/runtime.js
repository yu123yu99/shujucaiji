const DEFAULT_API_BASE_URL = '/api';
const DEFAULT_API_REQUEST_TIMEOUT_MS = 5000;
const DEFAULT_LABELER_MODEL_SOURCE = 'api';
const DEFAULT_LABELER_MODEL_PATH = 'data/models/yolov8n.onnx';
const DEFAULT_LABELER_BACKBONE = 'resnet50';
const DEFAULT_LABELER_API_PROVIDER = 'domestic';

function readNumberEnv(value, fallback) {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

export const runtimeConfig = Object.freeze({
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL || DEFAULT_API_BASE_URL,
  apiKey: import.meta.env.VITE_SYSTEM_API_KEY || '',
  apiRequestTimeoutMs: readNumberEnv(
    import.meta.env.VITE_API_REQUEST_TIMEOUT_MS,
    DEFAULT_API_REQUEST_TIMEOUT_MS
  ),
  labelerDefaults: Object.freeze({
    modelSource: import.meta.env.VITE_LABELER_DEFAULT_MODEL_SOURCE || DEFAULT_LABELER_MODEL_SOURCE,
    modelPath: import.meta.env.VITE_LABELER_DEFAULT_MODEL_PATH || DEFAULT_LABELER_MODEL_PATH,
    backbone: import.meta.env.VITE_LABELER_DEFAULT_BACKBONE || DEFAULT_LABELER_BACKBONE,
    apiProvider: import.meta.env.VITE_LABELER_DEFAULT_API_PROVIDER || DEFAULT_LABELER_API_PROVIDER
  })
});
