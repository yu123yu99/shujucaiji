export function getAsyncServiceNotice(status) {
  if (!status) {
    return null;
  }

  const redisOffline = status.redis_connected === false;
  const celeryOffline = status.celery_active === false;

  if (!redisOffline && !celeryOffline) {
    return null;
  }
  if (redisOffline && celeryOffline) {
    return {
      services: ['Redis', 'Celery'],
      message: 'Redis、Celery 服务离线，分布式锁、任务队列与依赖队列的异步能力暂不可用；仅不依赖队列的本地轻量操作可继续。'
    };
  }
  if (redisOffline) {
    return {
      services: ['Redis'],
      message: 'Redis 服务离线，依赖缓存与分布式锁的功能暂不可用。'
    };
  }
  return {
    services: ['Celery'],
    message: 'Celery Worker 离线；已支持的轻量任务会尝试本地降级通道，大批量采集、处理、预标注与导出建议启动 Worker 后执行。'
  };
}
