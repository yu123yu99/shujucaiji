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
      message: 'Redis、Celery 服务离线，分布式锁、异步训练与批处理任务暂不可用。'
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
    message: 'Celery 服务离线，异步训练与批处理任务暂不可用。'
  };
}
