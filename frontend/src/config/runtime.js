import { DEFAULT_LABELER_AI_MODEL_ROLE } from './modelRolePresets';

const DEFAULT_API_BASE_URL = '/api';
const DEFAULT_API_REQUEST_TIMEOUT_MS = 5000;
const DEFAULT_CRAWL_REQUEST_TIMEOUT_MS = 600000;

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
  crawlRequestTimeoutMs: readNumberEnv(
    import.meta.env.VITE_CRAWL_REQUEST_TIMEOUT_MS,
    DEFAULT_CRAWL_REQUEST_TIMEOUT_MS
  ),
  labelerDefaults: Object.freeze({
    modelSource: import.meta.env.VITE_LABELER_DEFAULT_MODEL_SOURCE || DEFAULT_LABELER_AI_MODEL_ROLE.modelSource,
    modelPath: import.meta.env.VITE_LABELER_DEFAULT_MODEL_PATH || DEFAULT_LABELER_AI_MODEL_ROLE.modelPath,
    backbone: import.meta.env.VITE_LABELER_DEFAULT_BACKBONE || DEFAULT_LABELER_AI_MODEL_ROLE.backbone,
    apiProvider: import.meta.env.VITE_LABELER_DEFAULT_API_PROVIDER || DEFAULT_LABELER_AI_MODEL_ROLE.apiProvider
  })
});
