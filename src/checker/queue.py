import time
from src.config.config_manager import ConfigManager

class QueueDiagnoser:
    """
    Redis 与 Celery 异步队列活体状态检测模块。
    负责分析中间件活跃度、队列挤压情况以及连接响应时延。
    """

    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager

    def check_redis_alive(self) -> dict:
        """评估 Redis 缓存与消息队列心跳时延"""
        broker_url = self.config.get("celery.broker_url", "redis://127.0.0.1:6379/0")

        # 允许外部注入 Redis 库做检查
        try:
            from src.config.redis_client import get_redis_client
            # 复用连接池，获取共享的客户端，避免每次都重新建立连接并消除 TCP 握手开销
            r = get_redis_client()
            
            # 只测量真正的 Redis 交互用时，排除建立 Socket 与验证的开销
            start_ping = time.perf_counter()
            r.ping()
            latency_ms = (time.perf_counter() - start_ping) * 1000.0

            # 顺便读取队列中的积压任务数
            queue_len = 0
            try:
                # 默认 celery 队列是 "celery"
                if not getattr(r, "is_mock", False):
                    queue_len = r.llen("celery")
            except Exception:
                pass

            return {
                "alive": True,
                "latency_ms": round(latency_ms, 3),
                "queue_backlog": queue_len,
                "status": "HEALTHY" if latency_ms < 30.0 else "WARNING",
                "details": f"Connected to {broker_url.split('@')[-1] if '@' in broker_url else broker_url}"
            }
        except ImportError:
            return {
                "alive": False,
                "latency_ms": None,
                "queue_backlog": 0,
                "status": "WARNING",
                "details": "redis library not installed. Skipping live redis ping."
            }
        except Exception as e:
            return {
                "alive": False,
                "latency_ms": None,
                "queue_backlog": 0,
                "status": "DANGER",
                "details": f"Redis connection failed: {str(e)}"
            }

    def check_celery_workers(self) -> dict:
        """检查 Celery Worker 在线节点数与健康度"""
        try:
            from celery import Celery
            broker_url = self.config.get("celery.broker_url", "redis://127.0.0.1:6379/0")
            app = Celery("shujucaiji", broker=broker_url)

            # 获取活跃的 worker 节点
            inspector = app.control.inspect(timeout=1.5)
            active_nodes = inspector.active() or {}
            ping_results = inspector.ping() or {}

            registered_workers = list(ping_results.keys())
            active_tasks_count = sum(len(tasks) for tasks in active_nodes.values()) if active_nodes else 0

            status = "HEALTHY" if registered_workers else "WARNING"
            if not registered_workers:
                details = (
                    "No Celery worker processes detected online; supported lightweight "
                    "background tasks may use local fallback, but start Celery Worker "
                    "before async training and large batch jobs."
                )
            else:
                details = f"Detected {len(registered_workers)} active worker nodes. Registered: {', '.join(registered_workers)}"

            return {
                "alive": True,
                "worker_count": len(registered_workers),
                "registered_workers": registered_workers,
                "active_tasks": active_tasks_count,
                "status": status,
                "details": details
            }
        except ImportError:
            return {
                "alive": False,
                "worker_count": 0,
                "registered_workers": [],
                "active_tasks": 0,
                "status": "WARNING",
                "details": (
                    "celery package not imported or configured; supported lightweight "
                    "background tasks may use local fallback, but configure Celery before "
                    "async training and large batch jobs."
                )
            }
        except Exception as e:
            return {
                "alive": False,
                "worker_count": 0,
                "registered_workers": [],
                "active_tasks": 0,
                "status": "WARNING",
                "details": (
                    f"Celery health check error: {str(e)}. Treating worker cluster as "
                    "unavailable; supported lightweight background tasks may use local "
                    "fallback, but start Celery Worker before async training and large "
                    "batch jobs."
                )
            }

    def run_all(self) -> dict:
        """执行完整队列系统体检"""
        redis_status = self.check_redis_alive()
        celery_status = self.check_celery_workers()

        overall = "HEALTHY"
        if redis_status["status"] == "DANGER" or celery_status["status"] == "DANGER":
            overall = "DANGER"
        elif redis_status["status"] == "WARNING" or celery_status["status"] == "WARNING":
            overall = "WARNING"

        return {
            "redis": redis_status,
            "celery": celery_status,
            "overall_status": overall
        }
