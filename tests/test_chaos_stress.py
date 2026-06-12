#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
高并发混沌与系统稳定性压力测试脚本 tests/test_chaos_stress.py
涵盖去重服务读写分离强刷防漏重、物理锁过期残留冷启动自愈、
以及带有多人协同 consensus_iou 数据表一键迁移至 PostgreSQL 目的端的事务一致性混沌压测。
"""
import os
import time
import json
import uuid
import shutil
import random
import threading
import concurrent.futures
from unittest.mock import patch, MagicMock
import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.repositories.image_repo import ImageRepository
from src.db.repositories.annotation_repo import AnnotationRepository
from src.db.repositories.task_repo import TaskRepository
from src.db.db_migrator import DBMigrationWizard
from src.config.file_lock import CrossPlatformFileLock
from src.db.models import Base, ImageModel, AnnotationModel, LidarAnnotationModel, VideoTaskModel, SystemStatusModel, AnnotationLockModel

def test_stress_deduplication_sync_flushing(tmp_path):
    """
    用例 1：去重服务写穿强刷与并发漏重混沌测试。
    模拟 10 个以上并发爬虫线程在毫秒级内同时写入同图指纹哈希的极端场景。
    使用 data_cleaner.py 实际的 bktree.lock 互斥锁逻辑，测试写时强刷(force=True)机制如何完美消除高并发漏重漏洞，确保最终仅入库 1 条唯一记录。
    """
    config = ConfigManager("config.yaml")
    base_test_dir = str(tmp_path / "dedup_chaos")

    if os.path.exists(base_test_dir):
        shutil.rmtree(base_test_dir, ignore_errors=True)
    os.makedirs(base_test_dir, exist_ok=True)

    # 动态载入配置参数，绝对不硬编码
    db_path = os.path.join(base_test_dir, "chaos_dedup.db")
    config.set("database.sqlite_path", db_path)
    config.set("database.db_type", "sqlite")

    # 模拟较大的同步冷却期，测试若无强刷机制下的严重漏重表现
    config.set("database.sync_cooldown_seconds", 10.0)

    # 初始化隔离的数据库与 Repo
    db = DBManager(config)
    image_repo = ImageRepository(db)

    # 强行刷新全局 BK-Tree 缓存
    db.dedup_service.init_bk_tree()

    # 并发测试参数从全局配置中提取 (兜底设为 12 个并发)
    concurrency_count = int(config.get("chaos_test.dedup_concurrency", 12))
    target_hash = "abcdef0123456789" # 同一张图片的特征指纹

    results = []
    results_lock = threading.Lock()

    def simulate_crawler_thread(worker_id):
        lock_path = config.get("database.bktree_lock_file", "data/locks/bktree.lock")
        os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)

        # 使用 CrossPlatformFileLock 进行独占锁定，模拟 data_cleaner.py 中的并发防漏重屏障
        lock = CrossPlatformFileLock(lock_path)
        try:
            # 模拟在 context 里阻塞式获取锁
            with lock:
                # 1. 优先拉取增量同步，清除冷却期影响
                db.sync_bk_tree(force=True)
                matches = db.bk_tree.search(target_hash, max_distance=5.0)

                if not matches:
                    # 2. 如果未检测到重复，执行物理指纹落盘
                    filename = f"chaos_frame_{worker_id}.jpg"
                    local_path = os.path.join(base_test_dir, filename)

                    # 写入图片并更新哈希
                    img_id = image_repo.add_image(filename, local_path)
                    image_repo.update_image_hash(img_id, target_hash)

                    with results_lock:
                        results.append({"worker_id": worker_id, "status": "inserted", "image_id": img_id})
                else:
                    with results_lock:
                        results.append({"worker_id": worker_id, "status": "blocked", "match_count": len(matches)})
        except Exception as err:
            with results_lock:
                results.append({"worker_id": worker_id, "status": "error", "error": str(err)})

    # 并发启动爬虫线程
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency_count) as executor:
        futures = [executor.submit(simulate_crawler_thread, i) for i in range(concurrency_count)]
        concurrent.futures.wait(futures)

    # 验证去重强刷表现
    inserted = [r for r in results if r["status"] == "inserted"]
    blocked = [r for r in results if r["status"] == "blocked"]

    # 校验去重在毫秒并发下的准确率：最多只允许 1 个线程成功插入，其它的全部被强刷出来的 BK-Tree 哈希精准拦截阻断
    assert len(inserted) == 1
    assert len(blocked) == concurrency_count - 1

    # 物理验证数据库中该指纹的唯一性
    all_imgs = db.get_all_images()
    valid_imgs = [img for img in all_imgs if img.get("image_hash") == target_hash]
    assert len(valid_imgs) == 1

    # 物理打扫战场
    db.Session.remove()
    db.engine.dispose()
    shutil.rmtree(base_test_dir, ignore_errors=True)
    print(f"[Chaos Test] Deduplication read-write separation and forced-flushing verified: Inserted=1, Blocked={len(blocked)}")

def test_chaos_physical_lock_recovery(tmp_path):
    """
    用例 2：物理锁过期残留冷启动自愈混沌测试。
    故意写入过期的残留锁文件(db_write.lock, finetune.lock, prelabel.lock)，
    模拟物理主机瞬间断电强杀进程导致的死锁场景。
    验证系统在冷启动或后续任务拉起时，能否通过 lease 心跳超时判定自愈解锁并正常重新加锁，防范系统挂起。
    """
    config = ConfigManager("config.yaml")
    base_test_dir = str(tmp_path / "lock_chaos")

    if os.path.exists(base_test_dir):
        shutil.rmtree(base_test_dir, ignore_errors=True)
    os.makedirs(base_test_dir, exist_ok=True)

    # 获取全局锁超时配置，自适应覆盖
    config.set("database.lock_timeout_seconds", 1.0) # 超时门限降至 1 秒方便压测

    # 模拟磁盘残留物理锁路径
    write_lock_file = os.path.join(base_test_dir, "db_write.lock")
    gpu_lock_file = os.path.join(base_test_dir, "finetune.lock")
    prelabel_lock_file = os.path.join(base_test_dir, "prelabel.lock")

    config.set("database.write_lock_file", write_lock_file)
    config.set("training.gpu_lock_file", gpu_lock_file)
    config.set("training.prelabel_lock_file", prelabel_lock_file)

    now = time.time()

    # 1. 模拟死锁场景：往残留锁文件中写入 10 秒前的“僵尸心跳租约” (超出 1s 门限)
    stale_lease = {
        "timestamp": now - 10.0,
        "pid": 99999, # 假装是一个已经彻底挂掉的进程 pid
        "holder": "CrossPlatformFileLock"
    }

    for l_path in [write_lock_file, gpu_lock_file, prelabel_lock_file]:
        os.makedirs(os.path.dirname(l_path), exist_ok=True)
        with open(l_path, "w", encoding="utf-8") as f:
            json.dump(stale_lease, f, indent=2)
        # 精准强改物理修改时间，触发双重兜底自愈
        os.utime(l_path, (now - 10.0, now - 10.0))

    # 2. 物理尝试获取 GPU 微调排他锁，验证其瞬间自愈清除并重新加锁
    gpu_lock = CrossPlatformFileLock(gpu_lock_file)
    acquired = gpu_lock.acquire()
    assert acquired is True

    # 原地通过句柄读取锁定内容，防止 Windows 下的读写冲突
    gpu_lock.handle.seek(0)
    content = gpu_lock.handle.read()
    new_data = json.loads(content)
    assert new_data["pid"] == os.getpid()
    assert new_data["timestamp"] >= now

    # 释放锁并完成自愈校验
    gpu_lock.release()

    # 3. 物理测试 SQLite db_write.lock 写事务残留锁的自愈落盘
    config.set("database.sqlite_path", os.path.join(base_test_dir, "chaos_write.db"))
    config.set("database.db_type", "sqlite")

    db = DBManager(config)

    # 再次人工在 data_locks 写入僵死写锁
    with open(write_lock_file, "w", encoding="utf-8") as f:
        json.dump(stale_lease, f, indent=2)
    os.utime(write_lock_file, (now - 10.0, now - 10.0))

    # 执行数据库写入事务，验证 session_scope 内部的 CrossPlatformFileLock 能够打破僵死写锁自愈，成功写入
    image_repo = ImageRepository(db)
    img_id = image_repo.add_image("test_recovery.jpg", str(tmp_path / "test_recovery.jpg"))
    assert img_id is not None

    # 确认数据库里有该记录
    retrieved = db.get_image_by_id(img_id)
    assert retrieved.get("filename") == "test_recovery.jpg"

    # 物理打扫战场
    db.Session.remove()
    db.engine.dispose()
    shutil.rmtree(base_test_dir, ignore_errors=True)
    print("[Chaos Test] Orphaned physical locks auto-healed and release-acquired successfully.")

def test_db_migration_validation():
    """
    用例 3：带有多人协同一致性判定 consensus_iou 记录的高并发 PostgreSQL 一键迁移事务完整性验证。
    构造包含 images 表、annotations(带有多人一致性 version/confidence 参数) 表、LidarAnnotationModel 表的源端数据。
    调用 DBMigrationWizard 迁移引擎，真实在 SQLite -> PostgreSQL mock 驱动间验证数据行不丢失，主外键关系无损。
    """
    config = ConfigManager("config.yaml")
    original_db_password = config.raw_config.get("database", {}).get("password")
    config.set("database.password", "mock-postgres-password")

    # 1. 物理创建内存源库 Source Engine 并写入测试 data (包含 consensus_iou 参数)
    src_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(src_engine)

    SrcSession = sessionmaker(bind=src_engine)
    src_session = SrcSession()

    # 写入带有多人一致性字段的种子数据
    img1 = ImageModel(
        id=101,
        filename="consensus_frame_1.jpg",
        local_path=os.path.abspath("consensus_frame_1.jpg"),
        status="completed",
        uncertainty_score=0.15,  # 主动学习不确定度
        locked_by=None
    )
    img2 = ImageModel(
        id=102,
        filename="consensus_frame_2.jpg",
        local_path=os.path.abspath("consensus_frame_2.jpg"),
        status="conflict",
        uncertainty_score=0.88,
        locked_by="user_labeler_1"
    )
    src_session.add_all([img1, img2])
    src_session.flush()

    # 写入高精 annotations 多人协同标定数据
    ann1 = AnnotationModel(
        id=1001,
        image_id=101,
        annotation_type="detection",
        label="car",
        box="[0.1, 0.1, 0.5, 0.5]",
        version=2,          # 多人标注合并版本数
        confidence=0.92     # 一致性共识 IoU 分数
    )
    ann2 = AnnotationModel(
        id=1002,
        image_id=102,
        annotation_type="detection",
        label="person",
        box="[0.2, 0.2, 0.4, 0.4]",
        version=1,
        confidence=0.45     # 低于 0.70 共识阈值，发生多人协作冲突
    )

    # 3D 点云雷达标注数据
    l_ann = LidarAnnotationModel(
        id=2001,
        image_id=101,
        box_pos='{"x":0.2,"y":2.0,"z":-0.5}',
        box_size='{"w":1.2,"h":2.2,"d":1.5}',
        box_yaw=0.3,
        label="car"
    )

    src_session.add_all([ann1, ann2, l_ann])
    src_session.commit()

    # 2. 物理创建目的端内存库 (用来仿真 PostgreSQL 迁移目的)
    dst_engine = create_engine("sqlite:///:memory:")

    wizard = DBMigrationWizard(config)

    # 3. 强力 Mock 数据库驱动，将目标地址重定向到 dst_engine 上
    import sys
    orig_psycopg2 = sys.modules.get("psycopg2")
    sys.modules["psycopg2"] = MagicMock()

    def mock_create_engine(url, *args, **kwargs):
        if "postgresql" in url:
            return dst_engine
        return src_engine

    try:
        with patch("src.db.db_migrator.create_engine", side_effect=mock_create_engine):
            with patch.object(config, "save_config") as mock_save:
                # 4. 执行一键迁移
                success = wizard.execute_migration()
                assert success is True
                assert mock_save.called is True

                # 5. 校验目的端，进行行数及多人协作字段完美校验
                DstSession = sessionmaker(bind=dst_engine)
                dst_session = DstSession()

                # 校验图片数
                assert dst_session.query(ImageModel).count() == 2
                img_consensus = dst_session.get(ImageModel, 101)
                assert img_consensus.uncertainty_score == 0.15

                img_conflict = dst_session.get(ImageModel, 102)
                assert img_conflict.locked_by == "user_labeler_1"
                assert img_conflict.uncertainty_score == 0.88

                # 校验 2D 多人协同判定标注数据
                assert dst_session.query(AnnotationModel).count() == 2
                ann_item1 = dst_session.get(AnnotationModel, 1001)
                assert ann_item1.version == 2
                assert ann_item1.confidence == 0.92

                ann_item2 = dst_session.get(AnnotationModel, 1002)
                assert ann_item2.version == 1
                assert ann_item2.confidence == 0.45

                # 校验 3D 雷达标注数据
                assert dst_session.query(LidarAnnotationModel).count() == 1
                lidar_item = dst_session.get(LidarAnnotationModel, 2001)
                assert lidar_item.box_yaw == 0.3
                assert "0.2" in lidar_item.box_pos

                dst_session.close()
    finally:
        # 清除 Mock，防止干扰其他测试用例
        if orig_psycopg2 is None:
            sys.modules.pop("psycopg2", None)
        else:
            sys.modules["psycopg2"] = orig_psycopg2
        config.set("database.password", original_db_password)

    src_session.close()
    print("[Chaos Test] PostgreSQL DB one-key migration validation verified successfully.")
