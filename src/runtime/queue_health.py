import socket
from urllib.parse import urlparse


def is_redis_available(broker_url: str, *, timeout_seconds: float = 1.0) -> bool:
    """检查 Redis 或 Redis Sentinel 队列入口是否可连接。"""
    try:
        parsed = urlparse(broker_url)
        if parsed.scheme == "redis+sentinel":
            first_node = parsed.netloc.split(",", 1)[0]
            if ":" in first_node:
                host, port_text = first_node.rsplit(":", 1)
            else:
                host, port_text = first_node, "26379"
            port = int(port_text)
        else:
            host = parsed.hostname or "127.0.0.1"
            port = parsed.port or 6379

        connection = socket.create_connection(
            (host, port),
            timeout=timeout_seconds,
        )
        connection.close()
        return True
    except (OSError, TypeError, ValueError):
        return False
