import { runtimeConfig } from './runtime';

function toWebSocketUrl(pathOrUrl) {
  const pageUrl = new URL(window.location.href);
  const wsProtocol = pageUrl.protocol === 'https:' ? 'wss:' : 'ws:';

  if (/^wss?:\/\//i.test(pathOrUrl)) {
    return pathOrUrl;
  }

  const apiBase = runtimeConfig.apiBaseUrl || '/api';
  const normalizedPath = pathOrUrl.startsWith('/') ? pathOrUrl : `/${pathOrUrl}`;
  if (normalizedPath === '/ws' || normalizedPath.startsWith('/ws/')) {
    return `${wsProtocol}//${pageUrl.host}${normalizedPath}`;
  }

  const basePath = apiBase.startsWith('/') ? apiBase : new URL(apiBase, pageUrl).pathname;
  const path = normalizedPath.startsWith(basePath) ? normalizedPath : `${basePath}${normalizedPath}`;

  return `${wsProtocol}//${pageUrl.host}${path}`;
}

export function createAuthenticatedWebSocket(pathOrUrl) {
  const url = toWebSocketUrl(pathOrUrl);
  const protocols = runtimeConfig.apiKey
    ? [`bearer.${runtimeConfig.apiKey}`]
    : undefined;
  return protocols ? new WebSocket(url, protocols) : new WebSocket(url);
}
