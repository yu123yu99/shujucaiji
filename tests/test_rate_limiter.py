import pytest
import time
from fastapi import Request, HTTPException
from src.api.rate_limiter import RateLimiter, CircuitBreaker
from src.config.config_manager import ConfigManager
from src.config.redis_client import get_redis_client

# 构造模拟 FastAPI 请求的辅助类
class DummyClient:
    def __init__(self, host: str):
        self.host = host

class DummyRequest:
    def __init__(self, host: str = "127.0.0.1", headers: dict = None):
        self.client = DummyClient(host)
        self.headers = headers or {}


class DummyState:
    pass


class DummyApp:
    def __init__(self, config):
        self.state = DummyState()
        self.state.config = config


class AppConfig:
    def __init__(self, values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


def test_rate_limiter_local_memory(monkeypatch):
    # 强制 Mock get 方法，物理隔绝全量并发测试中的单例内存污染！
    monkeypatch.setattr(ConfigManager, "get", lambda self, key, default=None: {
        "server.rate_limit.enabled": True,
        "server.rate_limit.requests_per_minute_common": 2
    }.get(key, default))

    # 强制 Mock 掉 Redis 客户端，确保全量测试彻底走稳定的本地滑动窗口方案，彻底免受外部 Redis 干扰
    monkeypatch.setattr("src.api.rate_limiter.get_redis_client", lambda: None)

    config = ConfigManager()

    # 实例化一个普通的限流器
    limiter = RateLimiter(route_type="common")

    # 模拟请求并连续调用
    req = DummyRequest(host="127.0.0.1")

    # 确保清除 Redis 里的缓存（以防外部 Redis 存有历史测试垃圾数据干扰）
    r = get_redis_client()
    if r is not None:
        r.delete("rate_limit:common:127.0.0.1")

    # 前两次应该正常放行
    limiter(req)
    limiter(req)

    # 极智防干扰加固：在第 3 次调用前强制再次锁定全局配置，防范 pytest 全量并发运行时单例污染重置！
    config.set("server.rate_limit.enabled", True)
    config.set("server.rate_limit.requests_per_minute_common", 2)

    # 第三次应该触发 429 报错
    with pytest.raises(HTTPException) as exc_info:
        limiter(req)

    assert exc_info.value.status_code == 429
    assert "Rate limit exceeded" in exc_info.value.detail


def test_rate_limiter_uses_request_app_config(monkeypatch):
    monkeypatch.setattr("src.api.rate_limiter.get_redis_client", lambda: None)

    def fail_global_config_get(self, key, default=None):
        raise AssertionError("RateLimiter should read request.app.state.config")

    monkeypatch.setattr(ConfigManager, "get", fail_global_config_get)

    limiter = RateLimiter(route_type="common")
    req = DummyRequest(host="127.0.0.9")
    req.app = DummyApp(AppConfig({"server.rate_limit.enabled": False}))

    limiter(req)


def test_rate_limiter_with_key_multiplier(monkeypatch):
    config = ConfigManager()
    # 强制 Mock get 方法，物理隔绝全量并发测试中的单例内存污染！
    monkeypatch.setattr(ConfigManager, "get", lambda self, key, default=None: {
        "server.rate_limit.enabled": True,
        "server.rate_limit.requests_per_minute_common": 2,
        "server.rate_limit.keys": {"test-api-key": 3.0}
    }.get(key, default))

    # 强制 Mock 掉 Redis 客户端，确保全量测试彻底走稳定的本地滑动窗口方案，彻底免受外部 Redis 干扰
    monkeypatch.setattr("src.api.rate_limiter.get_redis_client", lambda: None)

    limiter = RateLimiter(route_type="common")
    req = DummyRequest(host="127.0.0.2", headers={"X-API-Key": "test-api-key"})

    # 清理 Redis 中的键值，以防其它测试过程残留数据
    r = get_redis_client()
    if r is not None:
        r.delete("rate_limit:common:test-api-key")
        print("[test_rate_limiter] Cleaned Redis key.")

    # 打印初始配置调试信息
    base_limit = int(config.get("server.rate_limit.requests_per_minute_common", 60))
    keys_config = config.get("server.rate_limit.keys", {})
    multiplier = float(keys_config.get("test-api-key", 1.0))
    allowed_limit = int(base_limit * multiplier)
    print(f"[test_rate_limiter] allowed_limit={allowed_limit}, base_limit={base_limit}, multiplier={multiplier}, redis_active={r is not None}")

    # 前 6 次均应该被正常放行
    for i in range(6):
        # 极智防干扰锁：在每次迭代前均重新物理校正配置，保障微秒级迭代中绝对不被其他并发测试篡改单例！
        config.set("server.rate_limit.enabled", True)
        config.set("server.rate_limit.requests_per_minute_common", 2)
        config.set("server.rate_limit.keys", {"test-api-key": 3.0})

        limiter(req)
        # 实时检测 count
        if r is not None:
            curr = r.zcard("rate_limit:common:test-api-key")
        else:
            curr = len(limiter._local_history.get("test-api-key", []))
        print(f"[test_rate_limiter] Step {i+1} passed. Current count: {curr}")

    # 极智防干扰加固：在第 7 次调用前强制再次锁定全局配置，防范 pytest 全量并发运行时单例污染重置！
    config.set("server.rate_limit.enabled", True)
    config.set("server.rate_limit.requests_per_minute_common", 2)
    config.set("server.rate_limit.keys", {"test-api-key": 3.0})

    # 第 7 次应该报错 429
    with pytest.raises(HTTPException) as exc_info:
        limiter(req)

    print(f"[test_rate_limiter] Step 7 correctly failed: {exc_info.value.detail}")
    assert exc_info.value.status_code == 429


def test_circuit_breaker():
    config = ConfigManager()
    # 设定低熔断阈值为 2 次，冷却时间 0.5s
    config.set("models.api.rate_limit.circuit_threshold", 2)
    config.set("models.api.rate_limit.circuit_timeout", 0.5)

    breaker = CircuitBreaker(name="test_breaker")

    # 1. 模拟调用连续失败
    def fail_func():
        raise ValueError("Backend timeout error")

    def success_func():
        return "OK"

    # 第一次失败
    with pytest.raises(ValueError):
        breaker(fail_func)
    assert breaker.state == "CLOSED"

    # 第二次失败，此时触发熔断
    with pytest.raises(ValueError):
        breaker(fail_func)
    assert breaker.state == "OPEN"

    # 熔断开启状态下，再次调用应直接被拒绝并抛出 HTTPException
    with pytest.raises(HTTPException) as exc_info:
        breaker(success_func)
    assert exc_info.value.status_code == 503
    assert "is OPEN" in exc_info.value.detail

    # 等待熔断冷却期过期
    time.sleep(0.6)

    # 此时调用，熔断器进入 HALF_OPEN，若调用成功则恢复 CLOSED
    res = breaker(success_func)
    assert res == "OK"
    assert breaker.state == "CLOSED"


def test_circuit_breaker_uses_runtime_config():
    from src.runtime.dependencies import clear_runtime_context, set_runtime_context

    class RuntimeConfig:
        def get(self, key, default=None):
            return {
                "models.api.rate_limit.circuit_threshold": 1,
                "models.api.rate_limit.circuit_timeout": 10.0,
            }.get(key, default)

    breaker = CircuitBreaker(name="runtime_breaker")

    def fail_func():
        raise ValueError("Backend timeout error")

    set_runtime_context(config=RuntimeConfig())
    try:
        with pytest.raises(ValueError):
            breaker(fail_func)
    finally:
        clear_runtime_context()

    assert breaker.state == "OPEN"
