import time
import threading
from typing import Dict, Tuple, Callable, Any
from fastapi import Request, HTTPException
from src.config.redis_client import get_redis_client
from src.runtime.dependencies import get_runtime_config


def _get_request_config(request: Request):
    app = getattr(request, "app", None)
    state = getattr(app, "state", None)
    config = getattr(state, "config", None)
    return config if config is not None else get_runtime_config()


class RateLimiter:
    """
    基于 Redis / 内存双通道自适应网关速率限制器。
    在 Redis 可用时使用 Redis 做全局分布式频控；
    在 Redis 不可用时优雅退避至内存滑动窗口频控，防 OOM 与进程阻塞。
    支持不同接口类型（普通/重度算力）以及基于 API-Key 的多级分布式限流。
    """
    def __init__(self, route_type: str = "common"):
        self.route_type = route_type  # "common" 或 "heavy"
        self._local_history: Dict[str, list] = {}
        self._lock = threading.Lock()

    def __call__(self, request: Request):
        config = _get_request_config(request)
        enabled = config.get("server.rate_limit.enabled", True)
        if not enabled:
            return

        # 1. 根据接口类型及 API-Key 计算最终允许限额
        if self.route_type == "heavy":
            base_limit = int(config.get("server.rate_limit.requests_per_minute_heavy", 5))
        else:
            base_limit = int(config.get("server.rate_limit.requests_per_minute_common", 60))

        api_key = request.headers.get("X-API-Key", "")
        multiplier = 1.0
        if api_key:
            keys_config = config.get("server.rate_limit.keys", {})
            multiplier = float(keys_config.get(api_key, 1.0))

        allowed_limit = int(base_limit * multiplier)
        client_ip = request.client.host if request.client else "unknown"
        now = time.time()

        # 分布式频控的唯一键标识
        limit_id = api_key if api_key else client_ip
        r = get_redis_client()

        if r is not None:
            # 1. Redis 方案：基于滑动窗口 (Sorted Set) 实现精确频控
            key = f"rate_limit:{self.route_type}:{limit_id}"
            try:
                pipe = r.pipeline()
                # 移出 60s 之前的记录
                pipe.zremrangebyscore(key, 0, now - 60)
                # 获取当前窗口内的请求数
                pipe.zcard(key)
                # 写入当前请求，为了防止高频/测试极速循环下时间戳重合导致 Sorted Set member 冲突，加入随机 uuid 标识
                import uuid
                pipe.zadd(key, {f"{now}:{uuid.uuid4().hex[:6]}": now})
                # 设置网络自动生存期以防止内存无限增长
                pipe.expire(key, 65)
                _, current_count, _, _ = pipe.execute()

                if current_count >= allowed_limit:
                    raise HTTPException(
                        status_code=429,
                        detail=f"Too Many Requests. Rate limit exceeded ({allowed_limit}/min). Please slow down."
                    )
                return
            except HTTPException:
                raise
            except Exception as ex:
                print(f"[RateLimiter] Redis distributed rate limit failed, fallback to local memory: {ex}")

        # 2. 本地内存方案：滑动窗口退避
        with self._lock:
            # 1% 的概率进行全局过期 key 垃圾清理，彻底防范大量一次性恶意 IP 扫描引起的字典键无限膨胀
            import random
            if random.random() < 0.01:
                stale_keys = []
                for k, hist in list(self._local_history.items()):
                    if not hist or now - hist[-1] >= 60:
                        stale_keys.append(k)
                for k in stale_keys:
                    self._local_history.pop(k, None)

            history = self._local_history.get(limit_id, [])
            # 剔除 60 秒之前的历史记录
            history = [t for t in history if now - t < 60]
            if len(history) >= allowed_limit:
                self._local_history[limit_id] = history
                raise HTTPException(
                    status_code=429,
                    detail=f"Too Many Requests. Rate limit exceeded ({allowed_limit}/min). Please slow down."
                )
            history.append(now)
            self._local_history[limit_id] = history


class CircuitBreaker:
    """
    大模型三方 API 专用熔断保护器。
    状态机模式管理：CLOSED (关闭，正常调用), OPEN (开启，阻断并快速拒绝), HALF_OPEN (半开，探针测试)。
    """
    def __init__(self, name: str):
        self.name = name
        self.state = "CLOSED" # CLOSED, OPEN, HALF_OPEN
        self.failure_count = 0
        self.last_failure_time = 0.0
        self._lock = threading.Lock()

    def __call__(self, func: Callable, *args, **kwargs) -> Any:
        config = get_runtime_config()
        threshold = int(config.get("models.api.rate_limit.circuit_threshold", 5))
        timeout = float(config.get("models.api.rate_limit.circuit_timeout", 60.0))

        now = time.time()

        with self._lock:
            # 1. 如果是 OPEN 状态，检查是否过了冷却时间
            if self.state == "OPEN":
                if now - self.last_failure_time >= timeout:
                    self.state = "HALF_OPEN"
                    print(f"[CircuitBreaker - {self.name}] Entering HALF_OPEN state. Testing connection...")
                else:
                    # 直接阻断，快速失败，避免后端主线程雪崩
                    # 直接阻断，快速失败，避免后端主线程雪崩，并抛出符合网关协议的 503 异常
                    raise HTTPException(
                        status_code=503,
                        detail=f"Circuit Breaker [{self.name}] is OPEN. API requests are temporarily blocked."
                    )

        # 2. 执行目标 API 调用
        try:
            result = func(*args, **kwargs)

            with self._lock:
                if self.state == "HALF_OPEN":
                    print(f"[CircuitBreaker - {self.name}] Entering CLOSED state. Connection restored.")
                self.state = "CLOSED"
                self.failure_count = 0
            return result
        except Exception as exc:
            with self._lock:
                self.failure_count += 1
                self.last_failure_time = time.time()

                # 如果失败次数达到阈值，切换至 OPEN 状态
                if self.state in ("CLOSED", "HALF_OPEN") and self.failure_count >= threshold:
                    self.state = "OPEN"
                    print(f"[CircuitBreaker - {self.name}] Too many failures ({self.failure_count}). Entering OPEN state. Cooling down for {timeout}s...")
            raise exc

# 全局单例的限流器与熔断器组，保证状态统一管理
common_rate_limiter = RateLimiter("common")
heavy_rate_limiter = RateLimiter("heavy")
global_rate_limiter = common_rate_limiter
circuit_breakers: Dict[str, CircuitBreaker] = {
    "openai": CircuitBreaker("openai"),
    "claude": CircuitBreaker("claude"),
    "domestic": CircuitBreaker("domestic")
}
