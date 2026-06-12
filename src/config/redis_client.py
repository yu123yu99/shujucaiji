import redis
import socket
import threading
import time
from urllib.parse import urlparse
from typing import Optional, Any
from src.config.config_manager import ConfigManager

import queue

class InMemoryRedisMock:
    """
    进程内高可用线程安全 Redis 模拟器。
    用于在物理 Redis 服务离线时，作为内存级降级方案，
    并实现完整的进程内内存级 pub/sub 管道以支持测试套件与 WebSocket 同步逻辑。
    """
    is_mock = True

    def __init__(self):
        self._data = {}
        self._expires = {}
        self._lock = threading.RLock()
        self._pubsubs = []

    def get(self, key: str) -> Optional[bytes]:
        with self._lock:
            if key in self._expires and time.time() > self._expires[key]:
                self.delete(key)
                return None
            val = self._data.get(key)
            if val is None:
                return None
            if isinstance(val, bytes):
                return val
            if isinstance(val, str):
                return val.encode('utf-8')
            return str(val).encode('utf-8')

    def set(self, key: str, value: Any, ex: Optional[int] = None, px: Optional[int] = None, nx: bool = False, xx: bool = False) -> Optional[bool]:
        with self._lock:
            exists = key in self._data and (key not in self._expires or time.time() <= self._expires[key])
            if nx and exists:
                return None
            if xx and not exists:
                return None

            self._data[key] = value
            if ex:
                self._expires[key] = time.time() + ex
            elif px:
                self._expires[key] = time.time() + (px / 1000.0)
            elif key in self._expires:
                del self._expires[key]
            return True

    def expire(self, key: str, seconds: int) -> int:
        with self._lock:
            if key in self._data:
                self._expires[key] = time.time() + seconds
                return 1
            return 0

    def delete(self, *keys) -> int:
        with self._lock:
            count = 0
            for key in keys:
                if key in self._data:
                    del self._data[key]
                    if key in self._expires:
                        del self._expires[key]
                    count += 1
            return count

    def ping(self) -> bool:
        return True

    def publish(self, channel: str, message: Any) -> int:
        with self._lock:
            count = 0
            for ps in self._pubsubs:
                if channel in ps.channels:
                    # 放入 pubsub 的接收队列中，兼容 str 和 bytes 类型的通道名与数据
                    ps.queue.put({
                        'type': 'message',
                        'pattern': None,
                        'channel': channel.encode('utf-8') if isinstance(channel, str) else channel,
                        'data': message.encode('utf-8') if isinstance(message, str) else message
                    })
                    count += 1
            return count

    def zadd(self, key: str, mapping: dict) -> int:
        with self._lock:
            # 清理过期键
            if key in self._expires and time.time() > self._expires[key]:
                self.delete(key)

            if key not in self._data or not isinstance(self._data[key], dict):
                self._data[key] = {}

            added = 0
            for k, v in mapping.items():
                if k not in self._data[key]:
                    added += 1
                self._data[key][k] = float(v)
            return added

    def zremrangebyscore(self, key: str, min_score: Any, max_score: Any) -> int:
        with self._lock:
            # 清理过期键
            if key in self._expires and time.time() > self._expires[key]:
                self.delete(key)
                return 0

            if key not in self._data or not isinstance(self._data[key], dict):
                return 0

            try:
                min_val = float(min_score) if not isinstance(min_score, str) or min_score not in ('-inf', '+inf') else float('-inf')
            except ValueError:
                min_val = float('-inf') if min_score == '-inf' else float(min_score)

            try:
                max_val = float(max_score) if not isinstance(max_score, str) or max_score not in ('+inf', 'inf') else float('inf')
            except ValueError:
                max_val = float('inf') if max_score == '+inf' or max_score == 'inf' else float(max_score)

            to_remove = []
            for k, score in self._data[key].items():
                if min_val <= score <= max_val:
                    to_remove.append(k)

            for k in to_remove:
                del self._data[key][k]
            return len(to_remove)

    def zcard(self, key: str) -> int:
        with self._lock:
            # 清理过期键
            if key in self._expires and time.time() > self._expires[key]:
                self.delete(key)
                return 0

            if key not in self._data or not isinstance(self._data[key], dict):
                return 0
            return len(self._data[key])

    def pipeline(self):
        class PipelineMock:
            def __init__(self, parent_mock):
                self.parent = parent_mock
                self._calls = []

            def zadd(self, key: str, mapping: dict):
                self._calls.append(('zadd', (key, mapping), {}))
                return self

            def zremrangebyscore(self, key: str, min_score: Any, max_score: Any):
                self._calls.append(('zremrangebyscore', (key, min_score, max_score), {}))
                return self

            def zcard(self, key: str):
                self._calls.append(('zcard', (key,), {}))
                return self

            def expire(self, key: str, seconds: int):
                self._calls.append(('expire', (key, seconds), {}))
                return self

            def set(self, key: str, value: Any, ex: Optional[int] = None, px: Optional[int] = None, nx: bool = False, xx: bool = False):
                self._calls.append(('set', (key, value), {'ex': ex, 'px': px, 'nx': nx, 'xx': xx}))
                return self

            def get(self, key: str):
                self._calls.append(('get', (key,), {}))
                return self

            def delete(self, *keys):
                self._calls.append(('delete', keys, {}))
                return self

            def execute(self):
                results = []
                for name, args, kwargs in self._calls:
                    method = getattr(self.parent, name)
                    results.append(method(*args, **kwargs))
                self._calls.clear()
                return results
        return PipelineMock(self)

    def pubsub(self):
        class PubSubMock:
            def __init__(self, parent_mock):
                self.parent = parent_mock
                self.channels = set()
                self.queue = queue.Queue()

            def subscribe(self, *args):
                with self.parent._lock:
                    for ch in args:
                        self.channels.add(ch)
                    if self not in self.parent._pubsubs:
                        self.parent._pubsubs.append(self)

            def listen(self):
                while True:
                    try:
                        # 0.1秒超时，支持后台 daemon 线程优雅退出与定期释放 CPU 资源
                        msg = self.queue.get(timeout=0.1)
                        yield msg
                    except queue.Empty:
                        continue
        return PubSubMock(self)

_redis_conn = None

_last_mock_retry_at = 0.0


def reset_redis_client() -> None:
    global _redis_conn, _last_mock_retry_at
    _redis_conn = None
    _last_mock_retry_at = 0.0


def is_physical_redis_client(client: Any) -> bool:
    return client is not None and not getattr(client, "is_mock", False)


def _parse_sentinel_url(redis_url: str) -> tuple[list[tuple[str, int]], str, int]:
    parsed = urlparse(redis_url)
    sentinels = []
    for node in parsed.netloc.split(","):
        node = node.strip()
        if not node:
            continue
        if ":" in node:
            host, port_text = node.rsplit(":", 1)
            sentinels.append((host, int(port_text)))
        else:
            sentinels.append((node, 26379))

    path_parts = [part for part in parsed.path.split("/") if part]
    master_name = path_parts[0] if path_parts else "mymaster"
    db_num = int(path_parts[1]) if len(path_parts) > 1 else 0
    return sentinels, master_name, db_num


def _connect_physical_redis(config: ConfigManager) -> Optional[Any]:
    broker_url = config.get("celery.broker_url", "redis://127.0.0.1:6379/0")
    parsed = urlparse(broker_url)

    if parsed.scheme == "redis+sentinel":
        from redis.sentinel import Sentinel

        sentinels, master_name, db_num = _parse_sentinel_url(broker_url)
        sentinel = Sentinel(
            sentinels,
            socket_timeout=1.0,
            socket_connect_timeout=1.0,
        )
        client = sentinel.master_for(
            master_name,
            db=db_num,
            socket_timeout=1.0,
            socket_connect_timeout=1.0,
        )
        client.ping()
        return client

    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 6379
    db_num = int(parsed.path.replace('/', '') or 0)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.2)
    try:
        if sock.connect_ex((host, port)) != 0:
            return None
    finally:
        try:
            sock.close()
        except Exception:
            pass

    client = redis.Redis(
        host=host,
        port=port,
        db=db_num,
        socket_timeout=1.0,
        socket_connect_timeout=1.0
    )
    client.ping()
    return client


def get_redis_client() -> Any:
    """
    Return a shared Redis-compatible client.

    A real Redis client is preferred. If Redis is unreachable, the process keeps
    using the in-memory fallback but periodically retries the real endpoint so a
    late Redis start does not require restarting FastAPI.
    """
    global _redis_conn, _last_mock_retry_at

    config = ConfigManager()
    if _redis_conn is not None and is_physical_redis_client(_redis_conn):
        return _redis_conn

    if _redis_conn is not None:
        retry_interval = float(config.get("celery.redis_reconnect_interval_seconds", 5.0))
        now = time.time()
        if now - _last_mock_retry_at < retry_interval:
            return _redis_conn
        _last_mock_retry_at = now

    try:
        physical_client = _connect_physical_redis(config)
        if physical_client is not None:
            _redis_conn = physical_client
            return _redis_conn
    except Exception:
        pass

    if _redis_conn is None:
        _redis_conn = InMemoryRedisMock()
    return _redis_conn


def is_physical_redis_connected() -> bool:
    client = get_redis_client()
    if not is_physical_redis_client(client):
        return False

    try:
        client.ping()
        return True
    except Exception:
        reset_redis_client()
        try:
            client = get_redis_client()
        except Exception:
            return False
        return is_physical_redis_client(client)
