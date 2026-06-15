import os
import pytest
import datetime
import time
from unittest.mock import MagicMock
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.models import Base, ImageModel, EntityLockModel
from src.api.websocket_manager import WebSocketConnectionManager
from src.checker.healer import SystemAutoHealer

class DummyWebSocket:
    async def send_text(self, text):
        pass

def test_high_availability_locking_and_failover(tmp_path, monkeypatch):
    # 1. 物理隔离配置 SQLite，让 DBManager 连接 to 隔离的测试文件数据库
    db_path = tmp_path / "test_ha_locks.db"
    config = ConfigManager()
    
    # 备份原配置
    orig_db_type = config.get("database.db_type")
    orig_sqlite_path = config.get("database.sqlite_path")

    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(db_path))

    # 强制重新初始化 DBManager 单例
    db = DBManager(config)
    db._initialized = False
    db.__init__(config)

    # 确保建表
    Base.metadata.create_all(db.engine)

    # 写入基础测试图像（满足锁外键）
    with db.session_scope() as session:
        img = ImageModel(
            id=12345,
            filename="ha_test_frame.jpg",
            local_path=str(tmp_path / "ha_test_frame.jpg"),
            status="unlabeled"
        )
        session.add(img)

    # Mock Redis 连接状态为不可用
    monkeypatch.setattr("src.api.websocket_manager.is_physical_redis_connected", lambda: False)

    # 2. 实例化 WebSocketConnectionManager 并执行加锁
    manager = WebSocketConnectionManager()
    ws1 = DummyWebSocket()
    ws2 = DummyWebSocket()

    # 建立虚拟连接
    manager.active_connections.append(ws1)
    manager.active_connections.append(ws2)

    try:
        # alice 抢占 12345 图像的 box_999 锁，应该成功
        acquired, holder = manager.try_acquire_entity_lock(image_id=12345, box_id="box_999", username="alice", websocket=ws1)
        assert acquired is True
        assert holder == "alice"

        # 校验数据库中是否确有该锁
        with db.session_scope() as session:
            db_lock = session.query(EntityLockModel).filter(
                EntityLockModel.image_id == 12345,
                EntityLockModel.box_id == "box_999"
            ).first()
            assert db_lock is not None
            assert db_lock.locked_by == "alice"

        # bob 尝试抢占相同的锁，应该失败 (alice 仍持有且未超时)
        acquired, holder = manager.try_acquire_entity_lock(image_id=12345, box_id="box_999", username="bob", websocket=ws2)
        assert acquired is False
        assert holder == "alice"

        # 模拟租约超时：将 alice 的加锁时间手动倒退 40 秒
        with db.session_scope() as session:
            db_lock = session.query(EntityLockModel).filter(
                EntityLockModel.image_id == 12345,
                ImageModel.id == EntityLockModel.image_id, # 虽然可以直接用 filter 查找
                EntityLockModel.box_id == "box_999"
            ).first()
            db_lock.locked_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=40)

        # bob 再次抢占相同的锁，此时由于超时，应该强夺成功并持有
        acquired, holder = manager.try_acquire_entity_lock(image_id=12345, box_id="box_999", username="bob", websocket=ws2)
        assert acquired is True
        assert holder == "bob"

        # 释放锁，检查数据库是否删除了它
        manager.release_entity_lock(image_id=12345, box_id="box_999", username="bob")
        with db.session_scope() as session:
            db_lock = session.query(EntityLockModel).filter(
                EntityLockModel.image_id == 12345,
                EntityLockModel.box_id == "box_999"
            ).first()
            assert db_lock is None

        # 3. 验证 SystemAutoHealer 的过期实体锁自愈功能
        # 重新抢占锁，然后将时间设置为过期，接着调用 healer 强杀
        acquired, holder = manager.try_acquire_entity_lock(image_id=12345, box_id="box_999", username="alice", websocket=ws1)
        assert acquired is True

        with db.session_scope() as session:
            db_lock = session.query(EntityLockModel).filter(
                EntityLockModel.image_id == 12345,
                EntityLockModel.box_id == "box_999"
            ).first()
            db_lock.locked_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=40)

        healer = SystemAutoHealer(config)
        healer_res = healer.heal_zombie_entity_locks()
        assert healer_res["healed_count"] == 1

        with db.session_scope() as session:
            db_lock = session.query(EntityLockModel).filter(
                EntityLockModel.image_id == 12345,
                EntityLockModel.box_id == "box_999"
            ).first()
            assert db_lock is None

    finally:
        # 清理连接
        if ws1 in manager.active_connections:
            manager.active_connections.remove(ws1)
        if ws2 in manager.active_connections:
            manager.active_connections.remove(ws2)
        # 恢复原配置并重置 DBManager
        config.set("database.db_type", orig_db_type)
        config.set("database.sqlite_path", orig_sqlite_path)
        db._initialized = False
        db.__init__(config)
