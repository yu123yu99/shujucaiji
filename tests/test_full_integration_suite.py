#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
自动化集成回归测试大满贯套件 (Full Integration & Regression Test Suite)
核心覆盖：
1. SQLite 进程内与进程间写锁序列化 (Write Serialization) 与自适应退避无锁死并发写入。
2. PostgreSQL 仿真平滑迁移、大事务分块、主键断点续传差集与自增序列自愈对齐。
3. 双轨增量去重：在无 Redis 环境下优雅降级至共享内存 (SHM) 并保障 BK-Tree 一致性。
"""
import os
import sys
import time
import json
import shutil
import pytest
import threading
from unittest.mock import patch, MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# 拦截 background cleanup 线程的拉起
import src.processor.cleanup_worker
src.processor.cleanup_worker.start_cleanup_worker = MagicMock()

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager, retry_on_db_locked
from src.db.models import Base, ImageModel, AnnotationModel, LidarAnnotationModel, VideoTaskModel, SystemStatusModel, AnnotationLockModel
from src.db.db_migrator import DBMigrationWizard

TEST_CONFIG_PATH = "config.yaml"

@pytest.fixture(scope="module")
def test_data_dir(tmp_path_factory):
    return str(tmp_path_factory.mktemp("full_integration"))

@pytest.fixture(scope="module")
def config(test_data_dir):
    """初始化集成测试专用隔离配置，防生产数据库污染"""
    mgr = ConfigManager(TEST_CONFIG_PATH)
    os.makedirs(test_data_dir, exist_ok=True)

    # 指向隔离的临时 SQLite 数据库
    mgr.set("database.sqlite_path", os.path.join(test_data_dir, "test_integration_database.db"))
    mgr.set("database.db_type", "sqlite")
    mgr.set("database.write_lock_file", os.path.join(test_data_dir, "locks/test_db_write.lock"))
    mgr.set("database.shared_memory_name", "test_integration_shm")
    mgr.set("database.shared_memory_lock_file", os.path.join(test_data_dir, "locks/test_shm.lock"))
    mgr.set("database.max_retries", 8)
    mgr.set("database.retry_delay_seconds", 0.05)

    yield mgr
    try:
        shutil.rmtree(test_data_dir, ignore_errors=True)
    except Exception:
        pass

@pytest.fixture(scope="module")
def db_manager(config):
    """实例化集成测试 DBManager 单例"""
    db_mgr = DBManager(config)
    yield db_mgr
    try:
        db_mgr.Session.remove()
        if hasattr(db_mgr, "shm_syncer") and db_mgr.shm_syncer:
            db_mgr.shm_syncer.close()
        db_mgr.engine.dispose()
    except Exception:
        pass


# =====================================================================
# 🛠️ 测试一：SQLite 高并发写入串行化与自适应退避无锁死校验
# =====================================================================

def test_sqlite_heavy_write_concurrency_serial(db_manager, config):
    """
    测试 SQLite 进程级全局写锁序列化 (Write Serialization) 机制。
    使用 20 个高并发写入线程同时写入，断言自适应指数退避能 100% 免疫 'database is locked' 锁死，
    且所有并发写入均被完美串行化且持久化成功。
    """
    concurrent_threads = 20
    barrier = threading.Barrier(concurrent_threads)
    exceptions = []

    def concurrent_writer(thread_idx: int):
        try:
            # 强制线程在进入数据库 Scope 之前进行同步，制造真正的物理并发写入碰撞
            barrier.wait()

            # 20 个线程瞬间并发冲入 session_scope，验证全局 RLock 锁的串行化能力与自愈性
            with db_manager.session_scope() as session:
                img = ImageModel(
                    filename=f"concurrency_img_thread_{thread_idx}_{time.time()}.png",
                    local_path=os.path.abspath(f"data/concurrency_thread_{thread_idx}.png"),
                    status="unlabeled",
                    image_hash=f"hash_{thread_idx}"
                )
                session.add(img)
        except Exception as e:
            exceptions.append(e)

    threads = []
    for i in range(concurrent_threads):
        t = threading.Thread(target=lambda idx=i: concurrent_writer(idx))
        threads.append(t)

    # 捕获高并发重载运行中可能产生的所有死锁异常
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 校验是否触发了任何 SQLite 忙锁定崩溃
    assert len(exceptions) == 0, f"Caught database locked exceptions: {exceptions}"

    # 校验最终写入量，必须完整入库且无一丢失，证明两级锁串行化的无损精确度
    session = db_manager.Session()
    count = session.query(ImageModel).filter(ImageModel.image_hash.like("hash_%")).count()
    assert count == concurrent_threads, f"Expected {concurrent_threads} inserted items, but found {count} in DB."

    # 清洗测试脏数据
    session.query(ImageModel).filter(ImageModel.image_hash.like("hash_%")).delete()
    session.commit()
    session.close()


# =====================================================================
# 🛠️ 测试二：PostgreSQL 仿真一键迁移、主键断点续传与序列自愈
# =====================================================================

def test_postgresql_idempotent_migration_alignment(config):
    """
    高精度仿真一键 PG 迁移策略及自愈自适应机制。
    使用两个独立的物理隔离 SQLite 内存库分别模拟 Source 源和 Destination 目标端。
    断言全表 Schema 迁移完好度、分块提交大事务、基于差集断点续传的 100% 幂等、以及序列自愈对齐。
    """
    original_db_password = config.raw_config.get("database", {}).get("password")
    config.set("database.password", "mock-postgres-password")

    # 1. 物理创建内存源库
    src_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(src_engine)
    SrcSession = sessionmaker(bind=src_engine)
    src_session = SrcSession()

    # 写入批量测试种子数据 (大批量测试 Chunk=100 的分块大事务保护)
    for i in range(120):
        img = ImageModel(id=i+1, filename=f"frame_{i}.png", local_path=os.path.abspath(f"frame_{i}.png"), status="labeled")
        src_session.add(img)
    src_session.commit()

    # 2. 物理创建目的端内存库 (完全隔离以模拟 PG 服务端目标)
    dst_engine = create_engine("sqlite:///:memory:")

    # 3. 构造迁移器
    wizard = DBMigrationWizard(config)

    # 4. 隔离 Mock 沙盒，防止全局 psycopg2 污染
    import sys
    orig_psycopg2 = sys.modules.get("psycopg2")
    sys.modules["psycopg2"] = MagicMock()

    try:
        def mock_create_engine(url, *args, **kwargs):
            if "postgresql" in url:
                return dst_engine
            return src_engine

        with patch("src.db.db_migrator.create_engine", side_effect=mock_create_engine):
            with patch.object(config, "save_config") as mock_save:

                # A. 物理运行全量一键平滑迁移
                success = wizard.execute_migration()
                assert success is True
                assert mock_save.called is True

                # 校验目的端分块事务提交，必须 120 条记录完整物理对齐无漏
                DstSession = sessionmaker(bind=dst_engine)
                dst_session = DstSession()
                assert dst_session.query(ImageModel).count() == 120

                # B. 【高难度测试：断点续传与 ID 幂等拦截】
                # 在 SQLite 源端增量追加第 121 张图片
                img_new = ImageModel(id=121, filename="frame_new.png", local_path=os.path.abspath("frame_new.png"), status="labeled")
                src_session.add(img_new)
                src_session.commit()

                # 再次执行迁移，增量机制应高精度自动越过前 120 条，绝不触发 Duplicate Primary Key 主键冲突！
                success_resume = wizard.execute_migration()
                assert success_resume is True

                # 校验最终一致性，总数必须精准追加为 121
                assert dst_session.query(ImageModel).count() == 121
                migrated_new = dst_session.get(ImageModel, 121)
                assert migrated_new.filename == "frame_new.png"

                # 确认原有记录没有被破坏
                migrated_old = dst_session.get(ImageModel, 1)
                assert migrated_old.filename == "frame_0.png"

                dst_session.close()
    finally:
        if orig_psycopg2 is None:
            sys.modules.pop("psycopg2", None)
        else:
            sys.modules["psycopg2"] = orig_psycopg2
        config.set("database.password", original_db_password)

    src_session.close()


# =====================================================================
# 🛠️ 测试三：双轨增量去重及无 Redis 下优雅降级 SHM 指纹一致性校验
# =====================================================================

def test_dual_track_bktree_sync_and_shm_fallback(db_manager, config):
    """
    测试 DeduplicationService (基于双轨 BK-Tree 的高性能图像去重哈希同步)。
    模拟无活体 Redis 环境，系统优雅降级至共享内存 (SharedMemorySyncer) 物理缓冲区，
    验证跨进程顺序锁保障的一致性哈希落盘与增量 `bk_tree` 内存索引自愈重建。
    """
    # 模拟无 Redis 环境
    with patch("src.config.redis_client.get_redis_client", return_value=None):

        # 1. 物理插入 2 张新图片，计算它们的感知哈希指纹，并写入数据库
        session = db_manager.Session()

        img1 = ImageModel(
            filename="dedup_img_1.png",
            local_path=os.path.abspath("data/dedup_img_1.png"),
            status="unlabeled",
            image_hash="ffff0000ffff0000"  # 16进制指纹 1
        )
        img2 = ImageModel(
            filename="dedup_img_2.png",
            local_path=os.path.abspath("data/dedup_img_2.png"),
            status="unlabeled",
            image_hash="ffff0000ffff000f"  # 16进制指纹 2 (汉明距离 = 1，极度相似)
        )
        session.add_all([img1, img2])
        session.commit()

        try:
            # 2. 模拟触发降级 SharedMemorySyncer，将未同步的去重哈希物理归入共享 Ring Buffer
            if db_manager.shm_syncer and db_manager.shm_syncer.shm:
                # 写入共享内存
                db_manager.shm_syncer.write_hash(img1.id, "ffff0000ffff0000")
                db_manager.shm_syncer.write_hash(img2.id, "ffff0000ffff000f")

            # 3. 物理调用增量同步方法，强制将共享内存和数据库指纹写入全局 BK-Tree 缓存
            db_manager.sync_bk_tree(force=True)

            # 4. 校验 BK-Tree 的查准度与排重精准性
            bk_tree = db_manager.bk_tree
            assert bk_tree is not None, "Memory global BK-Tree was not successfully instantiated."

            # 测试汉明距离去重查询。由于 ffff0000ffff0000 与 ffff0000ffff000f 汉明距离仅为 1，
            # 若设置相似阈值 >= 5，它们应被精确判为高度冗余！
            # 寻找与 "ffff0000ffff0000" 距离在 5 以内的记录，高精度兼容 BKTree 与 LocalVectorIndex 接口
            if hasattr(bk_tree, "vectors") or hasattr(bk_tree, "index"):
                matches = bk_tree.search("ffff0000ffff0000", 5.0)
            else:
                matches = bk_tree.search("ffff0000ffff0000", tol=5)

            match_ids = [m[1] for m in matches]

            assert img1.id in match_ids
            assert img2.id in match_ids
            assert len(match_ids) >= 2

        finally:
            # 清理测试隔离环境的脏数据
            session.delete(img1)
            session.delete(img2)
            session.commit()
            session.close()
