import os
import time
import datetime
import pytest
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.models import Base

TEST_CONFIG_PATH = "config.yaml"
TEST_DATA_DIR = "data/test_runs_lock"

@pytest.fixture
def clean_db():
    """获取干净且独立的临时锁定测试数据库"""
    os.makedirs(TEST_DATA_DIR, exist_ok=True)
    config = ConfigManager(TEST_CONFIG_PATH)
    # 为测试配置特定的临时数据库及锁定超时时间 (0.2s 冷却)
    config.set("database.sqlite_path", os.path.join(TEST_DATA_DIR, "test_lock.db"))
    config.set("database.lock_timeout_seconds", 0.2)
    
    db_mgr = DBManager(config)
    # 强制创建测试图片
    img_id = db_mgr.add_image("test_lock_img.jpg", os.path.join(TEST_DATA_DIR, "test_lock_img.jpg"))
    
    yield db_mgr, img_id
    
    # 清理资源
    try:
        db_mgr.Session.remove()
        if hasattr(db_mgr, "shm_syncer") and db_mgr.shm_syncer:
            db_mgr.shm_syncer.close()
        db_mgr.engine.dispose()
        import gc
        gc.collect()
        import shutil
        shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)
    except Exception:
        pass

def test_image_locking_flow(clean_db):
    """
    测试图片标注协作排他锁机制的生命周期流程：
    加锁 -> 排他性校验 -> 自动解锁 -> 超时释放
    """
    db, img_id = clean_db
    
    # 1. 初始状态：未被锁定
    lock_status = db.check_image_lock(img_id)
    assert lock_status["is_locked"] is False
    assert lock_status["locked_by"] is None
    
    # 2. 第一阶段：用户 A 成功加锁
    success = db.lock_image(img_id, "user_A")
    assert success is True
    
    lock_status_A = db.check_image_lock(img_id)
    assert lock_status_A["is_locked"] is True
    assert lock_status_A["locked_by"] == "user_A"
    
    # 3. 第二阶段：在锁有效期内，用户 B 尝试加锁应失败
    success_B = db.lock_image(img_id, "user_B")
    assert success_B is False
    
    # 用户 A 再次加锁应成功（刷新锁定时间）
    success_A_again = db.lock_image(img_id, "user_A")
    assert success_A_again is True
    
    # 4. 第三阶段：用户 B 尝试解锁用户 A 的图片，应解锁失败
    success_unlock_B = db.unlock_image(img_id, "user_B")
    assert success_unlock_B is False
    
    # 5. 第四阶段：等待冷却时间 (0.2s) 过去，锁应自动失效（变为可解锁/可被抢占状态）
    time.sleep(0.25)
    
    # 锁已过期，用户 B 尝试解锁，应成功释放
    success_unlock_expired = db.unlock_image(img_id, "user_B")
    assert success_unlock_expired is True
    
    lock_status_expired = db.check_image_lock(img_id)
    assert lock_status_expired["is_locked"] is False
    assert lock_status_expired["locked_by"] is None
    
    # 6. 第五阶段：空闲状态下，用户 A 再次加锁并主动手动解锁
    assert db.lock_image(img_id, "user_A") is True
    assert db.unlock_image(img_id, "user_A") is True
    assert db.check_image_lock(img_id)["is_locked"] is False
