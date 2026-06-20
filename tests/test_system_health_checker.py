import os
import pytest
import sys
import types
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.models import Base, ImageModel
from src.checker.hardware import HardwareMonitor
from src.checker.database import DatabaseDiagnoser
from src.checker.queue import QueueDiagnoser
from src.checker.healer import SystemAutoHealer
from src.checker.report import ReportGenerator
from system_health_checker import build_arg_parser

@pytest.fixture(scope="module", autouse=True)
def setup_test_db():
    """在测试模块加载时自动创建所有的内存/临时数据库表"""
    config = ConfigManager()
    db = DBManager(config)
    Base.metadata.create_all(db.engine)
    yield
    try:
        db.Session.remove()
        db.engine.dispose()
    except Exception:
        pass

def test_hardware_monitor_runs_successfully():
    """测试硬件多核检测模块能否安全不崩溃地执行"""
    config = ConfigManager()
    monitor = HardwareMonitor(config)
    results = monitor.run_all()

    assert "cpu" in results
    assert "memory" in results
    assert "disk" in results
    assert "overall_status" in results
    assert results["cpu"]["cores"] >= 1
    assert 0.0 <= results["cpu"]["usage_percent"] <= 100.0
    assert results["memory"]["total_mb"] > 0.0
    assert results["disk"]["total_gb"] > 0.0


def test_health_checker_does_not_heal_by_default():
    parser = build_arg_parser()

    args = parser.parse_args([])

    assert args.heal is False


def test_database_diagnoser_latency_measurements():
    """测试数据库时延诊断及 SQL 执行是否能输出正确的微秒级耗时"""
    config = ConfigManager()
    diagnoser = DatabaseDiagnoser(config)
    results = diagnoser.measure_latency()

    assert "db_type" in results
    assert results["read_latency_ms"] is not None
    assert results["read_latency_ms"] >= 0.0
    assert results["read_status"] == "HEALTHY" or "ERROR" not in results["read_status"]
    assert results["write_latency_ms"] is not None
    assert results["write_latency_ms"] >= 0.0
    assert results["write_status"] == "HEALTHY" or "ERROR" not in results["write_status"]

def test_queue_diagnoser_safe_fallback():
    """测试队列诊断器在 Redis/Celery 模拟或不存在下的安全退出与诊断"""
    config = ConfigManager()
    diagnoser = QueueDiagnoser(config)
    results = diagnoser.run_all()

    assert "redis" in results
    assert "celery" in results
    assert "overall_status" in results


def test_queue_diagnoser_celery_offline_describes_limited_local_fallback(monkeypatch):
    class FakeInspector:
        def active(self):
            return {}

        def ping(self):
            return {}

    class FakeControl:
        def inspect(self, timeout=None):
            return FakeInspector()

    class FakeCelery:
        control = FakeControl()

        def __init__(self, *_args, **_kwargs):
            pass

    fake_celery_module = types.ModuleType("celery")
    fake_celery_module.Celery = FakeCelery
    monkeypatch.setitem(sys.modules, "celery", fake_celery_module)

    class FakeConfig:
        def get(self, key, default=None):
            return default

    result = QueueDiagnoser(FakeConfig()).check_celery_workers()

    assert result["status"] == "WARNING"
    assert result["worker_count"] == 0
    assert "supported lightweight background tasks" in result["details"]
    assert "large batch jobs" in result["details"]


def test_system_auto_healer_operations():
    """测试自愈清理机制：物理缓存清理与协作僵尸锁强杀流程"""
    config = ConfigManager()

    # 模拟在 data/processed 下创建一个 proc_ 开头的过期文件
    proc_dir = os.path.abspath(config.get("storage.processed_data_dir", "data/processed"))
    os.makedirs(proc_dir, exist_ok=True)
    temp_file = os.path.join(proc_dir, "proc_test_healer_dummy.png")

    with open(temp_file, "w") as f:
        f.write("dummy preview content")

    # 强制将文件的最后修改时间设为 1 小时前 (以触发过期)
    now = pytest.importorskip("time").time()
    os.utime(temp_file, (now - 3600, now - 3600))

    healer = SystemAutoHealer(config)
    results = healer.run_all()

    # 验证该过期 proc_* 预览文件被成功物理自愈清理
    assert results["preview_cache"]["cleaned_count"] >= 1
    assert not os.path.exists(temp_file)

    # 验证僵尸锁释放统计
    assert "zombie_locks" in results
    assert results["zombie_locks"]["healed_count"] >= 0

def test_system_auto_healer_developer_artifacts():
    """测试开发缓存与临时日志自愈清理机制"""
    config = ConfigManager()
    
    # 模拟在项目下生成一个临时的缓存目录及测试字节码
    cache_root = os.path.abspath(config.get("storage.cleanup.developer_artifacts.cache_root", "."))
    test_cache_dir = os.path.join(cache_root, "__pycache__")
    os.makedirs(test_cache_dir, exist_ok=True)
    dummy_cache_file = os.path.join(test_cache_dir, "dummy_test_healer.pyc")
    with open(dummy_cache_file, "w") as f:
        f.write("dummy pyc bytecode")
        
    # 模拟在 data 目录下生成一个 celery 重定向日志文件
    data_dir = os.path.abspath(config.get("storage.data_dir", "data"))
    os.makedirs(data_dir, exist_ok=True)
    dummy_log_file = os.path.join(data_dir, "celery-worker.stdout.log")
    with open(dummy_log_file, "w") as f:
        f.write("[test logs] worker started successfully.")
        
    healer = SystemAutoHealer(config)
    results = healer.run_all()
    
    # 验证返回值中包含了 developer_artifacts 的结果
    assert "developer_artifacts" in results
    assert results["developer_artifacts"]["status"] == "SUCCESS"
    
    # 验证模拟的 pyc 临时缓存目录及文件已被彻底自愈清理
    assert not os.path.exists(dummy_cache_file)
    # 验证模拟的 celery 运行重定向日志已被清除
    assert not os.path.exists(dummy_log_file)

def test_report_generator_markdown_output():
    """测试科幻质感 Markdown 体检巡检报告能否完整无误组装并持久化写盘"""
    config = ConfigManager()

    hw = {"cpu": {"cores": 8, "usage_percent": 12.5, "status": "HEALTHY"}, "memory": {"total_mb": 16384, "used_mb": 4096, "usage_percent": 25.0, "status": "HEALTHY"}, "disk": {"total_gb": 512, "used_gb": 128, "usage_percent": 25.0, "status": "HEALTHY"}, "overall_status": "HEALTHY"}
    db = {"db_type": "sqlite", "read_latency_ms": 1.25, "read_status": "HEALTHY", "write_latency_ms": 5.48, "write_status": "HEALTHY", "overall_status": "HEALTHY"}
    q = {"redis": {"alive": True, "latency_ms": 0.85, "queue_backlog": 0, "status": "HEALTHY", "details": "Redis is fine"}, "celery": {"alive": True, "worker_count": 1, "registered_workers": ["worker@node1"], "active_tasks": 0, "status": "HEALTHY", "details": "Celery is fine"}, "overall_status": "HEALTHY"}
    heal = {"preview_cache": {"cleaned_count": 5, "failed_count": 0, "max_age_seconds": 900, "directory": "data/processed"}, "zombie_locks": {"healed_count": 1, "lock_timeout_seconds": 900.0, "status": "SUCCESS"}, "status": "SUCCESS"}

    report_gen = ReportGenerator(config)
    report_file = report_gen.generate(hw, db, q, heal)

    assert os.path.exists(report_file)
    with open(report_file, "r", encoding="utf-8") as f:
        content = f.read()
        assert "🛡️ 系统健康状况与物理自愈巡检报告" in content
        assert "8 Cores" in content
        assert "SQLITE" in content
        assert "5 个超期文件" in content
        assert "1 个多人协作僵尸独占锁" in content

    # 清理生成的测试报告
    try:
        os.remove(report_file)
    except Exception:
        pass
