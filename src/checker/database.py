import time
from sqlalchemy import text
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager

class DatabaseDiagnoser:
    """
    数据库事务时延与配置状态检测模块。
    支持 SQLite 与 PostgreSQL 引擎自适应评测，并精确测量微秒级别事务处理耗时。
    """

    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        self.db = DBManager(config_manager)

    def measure_latency(self) -> dict:
        """微秒级数据库读取与写入事务时延评测"""
        db_type = self.config.get("database.db_type", "sqlite")

        # 1. 测量极速读取 (SELECT 1) 耗时
        start_read = time.perf_counter()
        session = self.db.Session()
        try:
            session.execute(text("SELECT 1")).scalar()
            read_latency_ms = (time.perf_counter() - start_read) * 1000.0
            read_status = "HEALTHY" if read_latency_ms < 50.0 else "WARNING"
        except Exception as e:
            read_latency_ms = -1.0
            read_status = f"ERROR: {str(e)}"
        finally:
            self.db.Session.remove()

        # 2. 测量事务写入 (UPDATE/INSERT) 耗时，测试真实的磁盘 I/O 或网络往返时延
        # 我们对 SystemStatus 表进行更新或在隔离作用域里完成自检测试，这里我们在 sys_status 表写一条自检记录
        from src.db.models import SystemStatusModel
        import datetime

        start_write = time.perf_counter()
        try:
            with self.db.session_scope() as sess:
                # 写入一个临时的健康自检心跳
                status_item = SystemStatusModel(
                    key="health_checker_ping",
                    value=f"OK;{datetime.datetime.utcnow().isoformat()}"
                )
                sess.merge(status_item) # 使用 merge 防范主键冲突，并触发 UPDATE/INSERT
            write_latency_ms = (time.perf_counter() - start_write) * 1000.0
            write_status = "HEALTHY" if write_latency_ms < 100.0 else "WARNING"
        except Exception as e:
            write_latency_ms = -1.0
            write_status = f"ERROR: {str(e)}"

        return {
            "db_type": db_type,
            "read_latency_ms": round(read_latency_ms, 3) if read_latency_ms >= 0 else None,
            "read_status": read_status,
            "write_latency_ms": round(write_latency_ms, 3) if write_latency_ms >= 0 else None,
            "write_status": write_status,
            "overall_status": "HEALTHY" if (read_status == "HEALTHY" and write_status == "HEALTHY") else "WARNING"
        }
