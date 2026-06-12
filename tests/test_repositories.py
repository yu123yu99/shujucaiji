#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
自动化单元测试 - 针对重构后的四大核心数据仓库（Repositories）
"""
import os
import shutil
import pytest
import datetime
import json
from unittest.mock import MagicMock
import src.processor.cleanup_worker
# 防止测试阶段拉起有阻塞风险的生产清理线程
src.processor.cleanup_worker.start_cleanup_worker = MagicMock()

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.repositories.system_status_repo import SystemStatusRepository
from src.db.repositories.task_repo import TaskRepository
from src.db.repositories.image_repo import ImageRepository
from src.db.repositories.annotation_repo import AnnotationRepository

TEST_CONFIG_PATH = "config.yaml"

@pytest.fixture(scope="module")
def test_data_dir(tmp_path_factory):
    return str(tmp_path_factory.mktemp("repositories"))

@pytest.fixture(scope="module")
def config(test_data_dir):
    """获取测试配置单例，指向测试专用数据库路径以防污染生产数据"""
    mgr = ConfigManager(TEST_CONFIG_PATH)
    os.makedirs(test_data_dir, exist_ok=True)
    mgr.set("database.db_type", "sqlite")
    mgr.set("database.sqlite_path", os.path.join(test_data_dir, "test_repo_database.db"))
    # 设置短超时以便于快速锁定测试
    mgr.set("database.lock_timeout_seconds", 2.0)
    yield mgr
    try:
        shutil.rmtree(test_data_dir, ignore_errors=True)
    except Exception:
        pass

@pytest.fixture(scope="module")
def db_manager(config):
    """初始化 DBManager 实例"""
    db_mgr = DBManager(config)
    yield db_mgr
    # 释放数据库资源连接
    try:
        db_mgr.Session.remove()
        if hasattr(db_mgr, "shm_syncer") and db_mgr.shm_syncer:
            db_mgr.shm_syncer.close()
        db_mgr.engine.dispose()
    except Exception:
        pass

@pytest.fixture
def system_status_repo(db_manager):
    return SystemStatusRepository(db_manager)

@pytest.fixture
def task_repo(db_manager):
    return TaskRepository(db_manager)

@pytest.fixture
def image_repo(db_manager):
    return ImageRepository(db_manager)

@pytest.fixture
def annotation_repo(db_manager):
    return AnnotationRepository(db_manager)


# ==========================================
# 1. SystemStatusRepository 单元测试
# ==========================================

def test_system_status_repository(system_status_repo):
    """测试系统配置与 Worker 状态存储、查询及删除"""
    key = "celery_worker_status:test_worker_1"
    val = "online"

    # 1. 初始获取应该为空
    assert system_status_repo.get_system_status(key) is None

    # 2. 设置状态
    system_status_repo.set_system_status(key, val)
    assert system_status_repo.get_system_status(key) == val

    # 3. 再次覆盖更新
    system_status_repo.set_system_status(key, "busy")
    assert system_status_repo.get_system_status(key) == "busy"

    # 4. 获取所有 Celery Workers
    workers = system_status_repo.get_all_celery_workers()
    assert len(workers) >= 1
    worker_names = [w["name"] for w in workers]
    assert "test_worker_1" in worker_names

    # 5. 删除记录
    deleted = system_status_repo.delete_system_status(key)
    assert deleted is True
    assert system_status_repo.get_system_status(key) is None

    # 6. 重复删除应该返回 False
    assert system_status_repo.delete_system_status(key) is False


# ==========================================
# 2. TaskRepository 单元测试
# ==========================================

def test_task_repository(task_repo):
    """测试视频任务创建、更新、单条查询、全量查询及删除"""
    task_id = "test_task_xyz_123"
    video_path = "data/raw/xyz.mp4"

    # 1. 确保初始时没有此任务
    assert task_repo.get_video_task_by_id(task_id) == {}

    # 2. 添加任务
    task_repo.add_video_task(task_id, video_path)
    task_info = task_repo.get_video_task_by_id(task_id)
    assert task_info["task_id"] == task_id
    assert task_info["video_path"] == video_path
    assert task_info["status"] == "processing"
    assert task_info["progress"] == 0

    # 3. 更新任务进度和消息
    task_repo.update_video_task(
        task_id=task_id,
        status="completed",
        progress=100.0,
        message="Done",
        processed_path="data/processed/xyz_out.mp4"
    )

    updated_info = task_repo.get_video_task_by_id(task_id)
    assert updated_info["status"] == "completed"
    assert updated_info["progress"] == 100
    assert updated_info["message"] == "Done"
    assert updated_info["processed_video_path"] == "data/processed/xyz_out.mp4"

    # 4. 获取所有任务列表并确认存在
    all_tasks = task_repo.get_all_video_tasks()
    assert len(all_tasks) >= 1
    task_ids = [t["task_id"] for t in all_tasks]
    assert task_id in task_ids

    # 5. 删除任务
    deleted = task_repo.delete_video_task(task_id)
    assert deleted is True
    assert task_repo.get_video_task_by_id(task_id) == {}


def test_task_repository_recovers_stale_processing_tasks(task_repo, db_manager):
    from src.db.models import VideoTaskModel

    task_id = "stale_processing_task"
    task_repo.add_video_task(task_id, "data/raw/missing.mp4")
    session = db_manager.Session()
    try:
        task = session.query(VideoTaskModel).filter_by(task_id=task_id).one()
        task.updated_at = datetime.datetime.utcnow() - datetime.timedelta(hours=2)
        session.commit()
    finally:
        db_manager.Session.remove()

    recovered = task_repo.recover_stale_processing_tasks(
        timeout_seconds=60,
        now=datetime.datetime.utcnow(),
    )

    assert recovered == 1
    recovered_task = task_repo.get_video_task_by_id(task_id)
    assert recovered_task["status"] == "failed"
    assert "recovered during startup" in recovered_task["message"].lower()
    task_repo.delete_video_task(task_id)


def test_system_status_repository_deletes_expired_prefixed_keys(system_status_repo, db_manager):
    from src.db.models import SystemStatusModel

    old_key = "export_status_old"
    fresh_key = "export_status_fresh"
    system_status_repo.set_system_status(old_key, "{}")
    system_status_repo.set_system_status(fresh_key, "{}")
    session = db_manager.Session()
    try:
        session.get(SystemStatusModel, old_key).updated_at = (
            datetime.datetime.utcnow() - datetime.timedelta(days=10)
        )
        session.commit()
    finally:
        db_manager.Session.remove()

    deleted = system_status_repo.delete_expired_statuses(
        prefixes=["export_status_"],
        max_age_seconds=86400,
        now=datetime.datetime.utcnow(),
    )

    assert deleted == 1
    assert system_status_repo.get_system_status(old_key) is None
    assert system_status_repo.get_system_status(fresh_key) == "{}"
    system_status_repo.delete_system_status(fresh_key)


def test_system_status_repository_deletes_completed_exports_with_missing_archives(
    system_status_repo,
    tmp_path,
):
    existing_zip = tmp_path / "existing.zip"
    existing_zip.write_bytes(b"zip")
    system_status_repo.set_system_status(
        "export_status_existing",
        json.dumps({"status": "completed", "zip_path": str(existing_zip)}),
    )
    system_status_repo.set_system_status(
        "export_status_missing",
        json.dumps({"status": "completed", "zip_path": str(tmp_path / "missing.zip")}),
    )
    system_status_repo.set_system_status(
        "export_status_processing",
        json.dumps({"status": "processing", "zip_path": ""}),
    )

    deleted = system_status_repo.delete_missing_export_statuses("export_status_")

    assert deleted == 1
    assert system_status_repo.get_system_status("export_status_existing") is not None
    assert system_status_repo.get_system_status("export_status_missing") is None
    assert system_status_repo.get_system_status("export_status_processing") is not None

    system_status_repo.delete_system_status("export_status_existing")
    system_status_repo.delete_system_status("export_status_processing")


def test_database_models_define_query_indexes_and_lock_uniqueness():
    from src.db.models import (
        AnnotationLockModel,
        AnnotationModel,
        ImageModel,
        LidarAnnotationModel,
        VideoTaskModel,
    )

    index_names = {
        index.name
        for model in [ImageModel, AnnotationModel, VideoTaskModel, AnnotationLockModel, LidarAnnotationModel]
        for index in model.__table__.indexes
    }

    assert "ix_images_status_created_at" in index_names
    assert "ix_annotations_image_type_version" in index_names
    assert "ix_video_tasks_status_updated_at" in index_names
    lock_index = next(
        index
        for index in AnnotationLockModel.__table__.indexes
        if index.name == "uq_annotation_locks_image_type"
    )
    assert lock_index.unique is True


# ==========================================
# 3. ImageRepository 单元测试
# ==========================================

def test_image_repository_crud_and_locks(image_repo, db_manager, tmp_path):
    """测试图片添加、属性更新、并发多用户协作锁争夺及不确定度计算机制"""
    # 模拟物理假图片文件，用以在删除时成功清理
    fake_img_path = os.path.abspath(tmp_path / "repo_img_1.png")
    with open(fake_img_path, "w") as f:
        f.write("mock_png")

    filename = "repo_img_1.png"

    # 1. 物理添加图片记录
    img_id = image_repo.add_image(filename, fake_img_path)
    assert img_id > 0

    # 2. 查询图片状态
    img_info = image_repo.get_image_by_id(img_id)
    assert img_info["filename"] == filename
    assert img_info["status"] == "unlabeled"

    # 3. 校验重复添加直接返回原 ID
    assert image_repo.add_image(filename, fake_img_path) == img_id

    # 4. 更新状态
    image_repo.update_image_status(img_id, "discarded")
    assert image_repo.get_image_by_id(img_id)["status"] == "discarded"

    # 恢复原状为测试加锁逻辑
    image_repo.update_image_status(img_id, "unlabeled")

    # 5. 用户 A 对图片进行加锁
    lock_success = image_repo.lock_image(img_id, "user_A")
    assert lock_success is True

    # 6. 用户 B 在锁有效期内尝试对同一图片加锁，应该失败
    lock_fail = image_repo.lock_image(img_id, "user_B")
    assert lock_fail is False

    # 7. 查看锁信息
    lock_status = image_repo.check_image_lock(img_id)
    assert lock_status["is_locked"] is True
    assert lock_status["locked_by"] == "user_A"

    # 8. 用户 B 尝试解锁，解锁人如果不一致或锁未超时，应该解锁失败
    unlock_fail = image_repo.unlock_image(img_id, "user_B")
    assert unlock_fail is False

    # 9. 用户 A 解锁，应该成功
    unlock_ok = image_repo.unlock_image(img_id, "user_A")
    assert unlock_ok is True
    assert image_repo.check_image_lock(img_id)["is_locked"] is False

    # 10. 测试主动学习不确定度更新与推荐
    image_repo.update_image_uncertainty(img_id, 0.85)
    assert image_repo.get_image_by_id(img_id)["uncertainty_score"] == 0.85 # 通过 direct query 获取，或者直接被 get_active_recommend_images 扫出来

    # 11. 特征哈希与 BK-Tree 功能测试
    image_repo.update_image_hash(img_id, "ffff0000ffff0000")
    assert image_repo.get_image_by_id(img_id)["image_hash"] == "ffff0000ffff0000"

    active_hashes = image_repo.get_all_active_hashes()
    assert len(active_hashes) >= 1
    assert active_hashes[0]["id"] == img_id
    assert active_hashes[0]["image_hash"] == "ffff0000ffff0000"

    # 12. 分页流式导出接口测试
    page_data = image_repo.get_images_page(0, 10)
    assert len(page_data) >= 1

    # 13. 推荐图像包含主动学习的哈希去重逻辑
    recommend_images = image_repo.get_active_recommend_images(limit=1)
    assert len(recommend_images) == 1
    assert recommend_images[0]["id"] == img_id

    # 14. 物理物理删除图片与本地假文件
    deleted = image_repo.delete_image(img_id)
    assert deleted is True
    assert not os.path.exists(fake_img_path)
    assert image_repo.get_image_by_id(img_id) == {}


def test_update_image_hash_missing_id_does_not_pollute_index(image_repo, db_manager):
    missing_id = 987654321
    hash_value = "1234567890abcdef"

    result = image_repo.update_image_hash(missing_id, hash_value)
    matches = db_manager.bk_tree.search(hash_value, tolerance=0)
    matched_ids = {item[1] for item in matches}

    assert result is False
    assert missing_id not in matched_ids


# ==========================================
# 4. AnnotationRepository 单元测试
# ==========================================

def test_annotation_repository_propagates_save_errors(annotation_repo, image_repo, tmp_path):
    img_path = tmp_path / "broken_single_save.jpg"
    img_path.write_bytes(b"not-a-real-image")
    img_id = image_repo.add_image("broken_single_save.jpg", str(img_path))

    with pytest.raises(KeyError):
        annotation_repo.save_annotations(
            img_id,
            "detection",
            [{"box": [0.0, 0.0, 1.0, 1.0]}],
        )

    assert annotation_repo.get_annotations_for_image(img_id) == []


def test_annotation_repository_propagates_batch_save_errors(annotation_repo, image_repo, tmp_path):
    img_path = tmp_path / "broken_batch_save.jpg"
    img_path.write_bytes(b"not-a-real-image")
    img_id = image_repo.add_image("broken_batch_save.jpg", str(img_path))

    with pytest.raises(KeyError):
        annotation_repo.save_annotations_batch([
            {
                "image_id": img_id,
                "annotation_type": "detection",
                "annotations": [{"box": [0.0, 0.0, 1.0, 1.0]}],
            }
        ])

    assert annotation_repo.get_annotations_for_image(img_id) == []


def test_annotation_repository_full_flow(annotation_repo, image_repo, tmp_path):
    """测试多版本标注保存、批处理保存、版本历史回滚、细粒度协作锁及3D雷达标注"""
    # 使用随机唯一文件名，强行在数据库中插入全新实体行，防御先前运行的老旧数据残留污染
    import uuid
    unique_name = f"repo_img_2_{uuid.uuid4().hex[:8]}.png"
    img_id = image_repo.add_image(unique_name, str(tmp_path / unique_name))

    # 1. 初始应没有任何标注
    assert annotation_repo.get_annotations_for_image(img_id) == []


    # 2. 写入版本 1 的 2D 目标检测标注
    v1_anns = [
        {"label": "pedestrian", "box": [0.1, 0.1, 0.4, 0.5], "is_ai": False},
        {"label": "car", "box": [0.5, 0.5, 0.8, 0.9], "is_ai": True, "confidence": 0.88}
    ]
    annotation_repo.save_annotations(img_id, "detection", v1_anns)

    # 3. 校验版本 1 的标注入库成功，且状态变迁为 'labeled'
    v1_db = annotation_repo.get_annotations_for_image(img_id)
    assert len(v1_db) == 2
    assert v1_db[0]["version"] == 1
    labels = [a["label"] for a in v1_db]
    assert "pedestrian" in labels
    assert "car" in labels

    img_info = image_repo.get_image_by_id(img_id)
    assert img_info["status"] == "labeled"

    # 4. 再次写入同一个图片同一个标注类型的版本 2，实现增量覆盖与多版本留痕
    v2_anns = [
        {"label": "car", "box": [0.5, 0.5, 0.8, 0.9], "is_ai": False, "confidence": 1.0}
    ]
    annotation_repo.save_annotations(img_id, "detection", v2_anns)

    # 5. 默认查询的是最新版本 (版本 2)
    v2_db = annotation_repo.get_annotations_for_image(img_id)
    assert len(v2_db) == 1
    assert v2_db[0]["version"] == 2
    assert v2_db[0]["label"] == "car"

    # 6. 查询标注历史版本图谱
    history = annotation_repo.get_annotation_history(img_id, "detection")
    assert len(history) == 2  # 版本 1 与 版本 2
    versions = [h["version"] for h in history]
    assert 1 in versions
    assert 2 in versions

    # 7. 回滚版本到版本 1
    rollback_ok = annotation_repo.rollback_annotation_version(img_id, "detection", 1)
    assert rollback_ok is True

    # 回滚本质是把版本 1 的标注拷贝为当前最高版本 + 1 (即版本 3) 重新保存
    v3_db = annotation_repo.get_annotations_for_image(img_id)
    assert len(v3_db) == 2
    assert v3_db[0]["version"] == 3

    # 8. 细粒度标注占用锁机制 (细粒度标注类型级别的多用户防冲突锁)
    # A 加锁
    assert annotation_repo.lock_image_fine_grained(img_id, "detection", "user_A") is True
    # B 加锁失败
    assert annotation_repo.lock_image_fine_grained(img_id, "detection", "user_B") is False
    # A 校验
    lock_info = annotation_repo.check_image_lock_fine_grained(img_id, "detection")
    assert lock_info["is_locked"] is True
    assert lock_info["locked_by"] == "user_A"
    # A 解锁
    assert annotation_repo.unlock_image_fine_grained(img_id, "detection", "user_A") is True

    # 9. 3D 激光雷达立体连线标注存取功能
    pos_data = {"x": 1.0, "y": 2.0, "z": -0.5}
    size_data = {"w": 1.6, "h": 2.1, "d": 4.5}
    yaw_val = 1.57

    lidar_ok = annotation_repo.save_lidar_annotations(
        image_id=img_id,
        label="truck",
        box_pos=pos_data,
        box_size=size_data,
        box_yaw=yaw_val,
        version=1
    )
    assert lidar_ok is True

    lidar_anns = annotation_repo.get_lidar_annotations(img_id)
    assert len(lidar_anns) == 1
    assert lidar_anns[0]["label"] == "truck"
    assert lidar_anns[0]["box_pos"] == pos_data
    assert lidar_anns[0]["box_size"] == size_data
    assert abs(lidar_anns[0]["box_yaw"] - yaw_val) < 1e-5

    # 10. 清理该图片
    image_repo.delete_image(img_id)
