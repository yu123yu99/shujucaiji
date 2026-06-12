import { runtimeConfig } from './runtime';

export function createAuthenticatedWebSocket(url) {
  const protocols = runtimeConfig.apiKey
    ? [`bearer.${runtimeConfig.apiKey}`]
    : undefined;
  return protocols ? new WebSocket(url, protocols) : new WebSocket(url);
}
