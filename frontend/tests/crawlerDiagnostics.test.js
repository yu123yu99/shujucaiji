import assert from 'node:assert/strict';
import test from 'node:test';

import { buildCrawlerFailureSummary } from '../src/utils/crawlerDiagnostics.js';


test('builds actionable crawler failure summary from structured diagnostics', () => {
  assert.deepEqual(
    buildCrawlerFailureSummary({
      status: 'empty',
      reason_code: 'access_denied',
      reason_label: '服务端拒绝访问',
      next_action: '确认授权后重试。',
      quality_filtered_count: 2,
      failure_events: [{ reason_code: 'access_denied' }, { reason_code: 'quality_filtered' }]
    }),
    {
      code: 'access_denied',
      label: '服务端拒绝访问',
      nextAction: '确认授权后重试。',
      eventCount: 2,
      qualityFilteredCount: 2
    }
  );
});


test('does not build failure guidance for successful crawl', () => {
  assert.equal(
    buildCrawlerFailureSummary({ status: 'success', reason_code: null }),
    null
  );
});
