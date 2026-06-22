const RESOLVER_QUALITIES = new Set(['balanced', 'best', 'compact']);
const DEFAULT_MAX_HEIGHT = 1080;


export function buildCrawlerResolverOptions({
  enabled = true,
  quality = 'balanced',
  maxHeight = DEFAULT_MAX_HEIGHT,
  allowSeparateAv = true
} = {}) {
  const normalizedHeight = Number(maxHeight);
  return {
    mode: enabled ? 'auto' : 'off',
    quality: RESOLVER_QUALITIES.has(quality) ? quality : 'balanced',
    max_height: Number.isFinite(normalizedHeight) && normalizedHeight > 0
      ? Math.round(normalizedHeight)
      : DEFAULT_MAX_HEIGHT,
    allow_separate_av: Boolean(allowSeparateAv)
  };
}


export function buildCrawlerResolverSummary(diagnostics) {
  if (!diagnostics?.resolver_attempted) return null;
  return {
    provider: diagnostics.resolver_provider || 'unknown',
    protocol: diagnostics.resolver_protocol || 'unknown',
    format: diagnostics.resolver_format || 'unknown',
    ffmpegUsed: diagnostics.ffmpeg_used === true
  };
}
