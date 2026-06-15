#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Pytest 全局生命周期与安全防护罩 conftest.py
在用例扫描第一微秒加载，自动熔断高悬挂的定时清理线程并对配置单例实施内存热注入重定向，完美消除 SQLite 互锁死锁隐患。
"""
import os
import shutil
import uuid
from unittest.mock import MagicMock
import pytest

# ==========================================
# 0. 终极防御：强行 Mock 掉 pycuda/tensorrt，防止其在 Windows 自动化测试下触发 GPU Context 初始化卡死
# ==========================================
import sys
from types import ModuleType
from importlib.machinery import ModuleSpec

def create_mock_module(name):
    mock_mod = ModuleType(name)
    mock_mod.__spec__ = ModuleSpec(name, None)
    return mock_mod

sys.modules['pycuda'] = create_mock_module('pycuda')
sys.modules['pycuda.driver'] = create_mock_module('pycuda.driver')
sys.modules['pycuda.autoinit'] = create_mock_module('pycuda.autoinit')
sys.modules['tensorrt'] = create_mock_module('tensorrt')
print("[Conftest SafeGuard] Successfully mocked pycuda & tensorrt globally to prevent CUDA hangs.")

# ==========================================
# 1. 终极防御：在任何 import 发生前拦截 start_cleanup_worker
# ==========================================
try:
    import src.processor.cleanup_worker
    src.processor.cleanup_worker.start_cleanup_worker = MagicMock()
    print("[Conftest SafeGuard] Successfully mocked start_cleanup_worker globally.")
except Exception as ex:
    print(f"[Conftest SafeGuard] Failed to mock start_cleanup_worker: {ex}")

# ==========================================
# 1.5 终极防御：强力熔断 Windows 下易发生内核句柄泄漏卡死的多进程共享内存同步器
# ==========================================
try:
    import src.db.shared_memory_syncer
    src.db.shared_memory_syncer.SharedMemorySyncer = MagicMock()
    print("[Conftest SafeGuard] Successfully mocked SharedMemorySyncer globally.")
except Exception as ex:
    print(f"[Conftest SafeGuard] Failed to mock SharedMemorySyncer: {ex}")

# ==========================================
# 2. 内存热注入：强制重定向全局 ConfigManager 数据库路径
# ==========================================

try:
    from src.config.config_manager import ConfigManager
    TEST_TEMP_ROOT = os.path.abspath(os.path.join(".tmp", "pytest"))
    os.makedirs(TEST_TEMP_ROOT, exist_ok=True)
    TEST_DATA_DIR = os.path.join(TEST_TEMP_ROOT, f"global_{uuid.uuid4().hex}")
    os.makedirs(TEST_DATA_DIR, exist_ok=True)

    cfg = ConfigManager()
    # 彻底拦截，强行将所有测试过程的数据库读写锁定在系统临时目录下，保证 100% 隔离安全
    cfg.set("database.db_type", "sqlite")
    cfg.set("database.sqlite_path", os.path.join(TEST_DATA_DIR, "test_global_database.db"))
    cfg.set("database.journal_mode", "OFF")
    cfg.set("database.sqlite_journal_fallback_mode", "OFF")
    cfg.set("database.vector_deduplication.index_save_path", os.path.join(TEST_DATA_DIR, "test_vector_index"))
    cfg.set("storage.temp_upload_dir", os.path.join(TEST_DATA_DIR, "temp_uploads"))
    cfg.set("storage.raw_data_dir", os.path.join(TEST_DATA_DIR, "raw"))
    cfg.set("storage.model_dir", os.path.join(TEST_DATA_DIR, "models"))
    cfg.set("storage.export_dir", os.path.join(TEST_DATA_DIR, "exports"))
    cfg.set("storage.export_temp_dir", os.path.join(TEST_DATA_DIR, "temp_exports"))
    cfg.set("storage.cleanup.enabled", False)

    # 强制隔离 save_config，避免任何单元测试在执行过程中并发写入主 config.yaml 造成污染
    def mock_save_config(self, config_path="config.yaml"):
        test_path = os.path.join(TEST_DATA_DIR, "test_config.yaml")
        with open(test_path, "w", encoding="utf-8") as f:
            import yaml
            yaml.safe_dump(self._config, f, default_flow_style=False, allow_unicode=True)

    ConfigManager.save_config = mock_save_config
    print("[Conftest SafeGuard] Successfully hot-injected ConfigManager singleton and isolated save_config globally.")
except Exception as ex:
    print(f"[Conftest SafeGuard] Failed to hot-inject ConfigManager: {ex}")

import copy

@pytest.fixture(scope="function", autouse=True)
def isolate_config_per_test():
    """在每个测试用例执行前后，物理备份并恢复 ConfigManager 单例的内存配置与 FastAPI app.state 状态，防止测试用例之间相互污染"""
    from src.config.config_manager import ConfigManager
    from main import app
    cfg = ConfigManager()
    backup_config = copy.deepcopy(cfg._config)
    
    # 备份全局 app.state 中的 config 和 db
    has_app_config = hasattr(app.state, "config")
    has_app_db = hasattr(app.state, "db")
    backup_app_config = app.state.config if has_app_config else None
    backup_app_db = app.state.db if has_app_db else None
    
    yield
    
    cfg._config = backup_config
    
    # 恢复全局 app.state 中的 config 和 db，防止其他测试用例的覆盖泄露到当前用例
    if has_app_config:
        app.state.config = backup_app_config
    elif hasattr(app.state, "config"):
        delattr(app.state, "config")
        
    if has_app_db:
        app.state.db = backup_app_db
    elif hasattr(app.state, "db"):
        delattr(app.state, "db")

@pytest.fixture(scope="function", autouse=True)
def isolate_training_dispatcher_queue():
    """隔离本地微调调度器的类级等待队列，防止后台 worker 跨测试泄漏任务"""
    from src.trainer.task_dispatcher import TrainingTaskDispatcher
    reset_queue = getattr(TrainingTaskDispatcher, "reset_local_queue", None)
    if reset_queue:
        reset_queue(wait=True, timeout=1.0)
    yield
    if reset_queue:
        reset_queue(wait=True, timeout=1.0)

@pytest.fixture(scope="session", autouse=True)
def cleanup_global_test_assets():
    """在整个 pytest 测试会话结束后，自动打扫全局测试临时目录"""
    yield
    try:
        # 关闭数据库引擎，确保 Windows 下物理文件被完全释放
        from main import app
        if hasattr(app.state, "db") and app.state.db:
            db = app.state.db
            db.Session.remove()
            if hasattr(db, "shm_syncer") and db.shm_syncer:
                db.shm_syncer.close()
            db.engine.dispose()
    except Exception:
        pass

    # 尝试彻底物理打扫垃圾
    try:
        test_data_dir = globals().get("TEST_DATA_DIR")
        if test_data_dir:
            shutil.rmtree(test_data_dir, ignore_errors=True)
    except Exception:
        pass
