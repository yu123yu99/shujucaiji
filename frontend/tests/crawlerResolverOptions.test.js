import assert from 'node:assert/strict';
import test from 'node:test';

import {
  buildCrawlerResolverOptions,
  buildCrawlerResolverSummary
} from '../src/utils/crawlerResolverOptions.js';


test('builds safe automatic resolver options from simple UI values', () => {
  assert.deepEqual(
    buildCrawlerResolverOptions({
      enabled: true,
      quality: 'balanced',
      maxHeight: 1080,
      allowSeparateAv: true
    }),
    {
      mode: 'auto',
      quality: 'balanced',
      max_height: 1080,
      allow_separate_av: true
    }
  );

  assert.equal(
    buildCrawlerResolverOptions({ enabled: false }).mode,
    'off'
  );
});


test('normalizes unsupported quality and height values to UI defaults', () => {
  assert.deepEqual(
    buildCrawlerResolverOptions({
      enabled: true,
      quality: 'raw-yt-dlp-expression',
      maxHeight: -1,
      allowSeparateAv: false
    }),
    {
      mode: 'auto',
      quality: 'balanced',
      max_height: 1080,
      allow_separate_av: false
    }
  );
});


test('builds a concise non-sensitive resolver diagnostics summary', () => {
  assert.deepEqual(
    buildCrawlerResolverSummary({
      resolver_attempted: true,
      resolver_provider: 'yt_dlp',
      resolver_protocol: 'https',
      resolver_format: '1080p',
      ffmpeg_used: true,
      video_url: 'https://cdn.example.test/video.mp4'
    }),
    {
      provider: 'yt_dlp',
      protocol: 'https',
      format: '1080p',
      ffmpegUsed: true
    }
  );
  assert.equal(buildCrawlerResolverSummary({ resolver_attempted: false }), null);
});
