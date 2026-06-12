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

test('reports only Celery when Celery is offline', () => {
  assert.deepEqual(
    getAsyncServiceNotice({ redis_connected: true, celery_active: false }),
    {
      services: ['Celery'],
      message: 'Celery 服务离线，异步训练与批处理任务暂不可用。'
    }
  );
});

test('reports both services without claiming a fake local fallback', () => {
  assert.deepEqual(
    getAsyncServiceNotice({ redis_connected: false, celery_active: false }),
    {
      services: ['Redis', 'Celery'],
      message: 'Redis、Celery 服务离线，分布式锁、异步训练与批处理任务暂不可用。'
    }
  );
});
