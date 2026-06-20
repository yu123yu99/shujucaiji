import assert from 'node:assert/strict';
import test from 'node:test';

import { getAsyncServiceNotice } from '../src/utils/systemStatus.js';

test('returns no warning when asynchronous services are healthy', () => {
  assert.equal(
    getAsyncServiceNotice({ redis_connected: true, celery_active: true }),
    null
  );
});

test('reports only Redis when Redis is offline', () => {
  assert.deepEqual(
    getAsyncServiceNotice({ redis_connected: false, celery_active: true }),
    {
      services: ['Redis'],
      message: 'Redis 服务离线，依赖缓存与分布式锁的功能暂不可用。'
    }
  );
});

test('reports only Celery when Celery is offline with limited local fallback guidance', () => {
  assert.deepEqual(
    getAsyncServiceNotice({ redis_connected: true, celery_active: false }),
    {
      services: ['Celery'],
    message: 'Celery Worker 离线；已支持的轻量任务会尝试本地降级通道，大批量采集、处理、预标注与导出建议启动 Worker 后执行。'
    }
  );
});

test('reports both services as unavailable when Redis and Celery are offline', () => {
  assert.deepEqual(
    getAsyncServiceNotice({ redis_connected: false, celery_active: false }),
    {
      services: ['Redis', 'Celery'],
      message: 'Redis、Celery 服务离线，分布式锁、任务队列与依赖队列的异步能力暂不可用；仅不依赖队列的本地轻量操作可继续。'
    }
  );
});
