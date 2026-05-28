import redis
from urllib.parse import urlparse
from typing import Optional
from src.config.config_manager import ConfigManager

_redis_conn = None

def get_redis_client() -> Optional[redis.Redis]:
    """
    懒加载并获取全局的 Redis 客户端连接。
    动态读取 config.yaml 中的 celery.broker_url 参数作为连接依据，消除硬编码。
    若服务未就绪，返回 None 以优雅降级到本地物理介质。
    符合单一职责（SRP）与高容错性设计。
    """
    global _redis_conn
    if _redis_conn is not None:
        return _redis_conn
        
    config = ConfigManager()
    broker_url = config.get("celery.broker_url", "redis://127.0.0.1:6379/0")
    try:
        parsed = urlparse(broker_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 6379
        db_num = int(parsed.path.replace('/', '') or 0)
        
        # 尝试实例化 Redis 连接并测试心跳，设置 1.0s 超时防长时间悬挂
        r = redis.Redis(
            host=host, 
            port=port, 
            db=db_num, 
            socket_timeout=1.0,
            socket_connect_timeout=1.0
        )
        r.ping()
        _redis_conn = r
        return _redis_conn
    except Exception:
        # 心跳测试不通过，降级使用物理文件存储介质
        return None
