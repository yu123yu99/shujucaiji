const DEFAULT_API_BASE_URL = '/api';
const DEFAULT_API_REQUEST_TIMEOUT_MS = 5000;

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
  )
});
