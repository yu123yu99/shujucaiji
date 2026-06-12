import os
import time
import json
import pytest
import numpy as np
from fastapi import HTTPException
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.models import Base
from src.processor.lidar_service import LidarService
from src.trainer.finetune_service import FinetuneService

@pytest.fixture(scope="module", autouse=True)
def setup_test_environment():
    """测试前置环境搭建，在内存/临时数据库中建表"""
    config = ConfigManager()
    db = DBManager(config)
    Base.metadata.create_all(db.engine)
    yield
    try:
        db.Session.remove()
        db.engine.dispose()
    except Exception:
        pass

def test_lidar_service_pointcloud_and_cache():
    """测试 LidarService：点云自适应生成、持久化及八叉树缓存切片与贴地"""
    config = ConfigManager()
    db = DBManager(config)
    lidar_service = LidarService(config, db=db)

    # 1. 模拟一个图片 ID 9999
    image_id = 9999

    # 获取点云，由于是首次获取且物理 BIN 文件不存在，它会自动生成并持久化
    pts = lidar_service.get_pointcloud(image_id)
    assert pts is not None
    assert len(pts) > 0
    assert pts.shape[1] == 4  # x, y, z, intensity

    # 2. 验证物理 BIN 文件已被自适应持久化写盘
    image_info = db.get_image_by_id(image_id)
    img_path = image_info["local_path"] if image_info else os.path.join(config.get("storage.raw_data_dir", "data/raw"), f"{image_id}.png")
    base_name, _ = os.path.splitext(img_path)
    pc_file_path = f"{base_name}.bin"
    assert os.path.exists(pc_file_path)

    # 3. 测试 get_octree_slice 视锥裁剪
    frustum_min = [-1.0, -1.0, -2.0]
    frustum_max = [1.0, 1.0, 2.0]
    sliced_pts, count, total_count = lidar_service.get_octree_slice(image_id, frustum_min, frustum_max)

    assert count <= total_count
    assert total_count == len(pts)
    if count > 0:
        assert sliced_pts.shape[1] == 4

    # 4. 测试 snap_to_ground 地面拟合磁吸
    snap_res = lidar_service.snap_to_ground(0.0, 0.0, 0.8)
    assert "snap_z" in snap_res
    assert "pitch_slope" in snap_res
    assert "roll_slope" in snap_res

    # 清除测试产生的 BIN 文件
    try:
        if os.path.exists(pc_file_path):
            os.remove(pc_file_path)
    except Exception:
        pass

def test_finetune_service_sandbox_path_validation():
    """测试 FinetuneService：沙箱路径防穿越安全校验"""
    config = ConfigManager()
    service = FinetuneService(config)

    # 1. 测试安全路径 (处于 data/models 之下)
    model_dir = config.get("storage.model_dir", "data/models")
    safe_path = os.path.join(model_dir, "test_model.onnx")
    # 不应抛出异常
    service.verify_model_path_safe(safe_path)

    # 2. 测试不安全路径 (路径越权穿越)
    unsafe_path = os.path.join(model_dir, "..", "..", "config.yaml")
    with pytest.raises(HTTPException) as exc_info:
        service.verify_model_path_safe(unsafe_path)
    assert exc_info.value.status_code == 403
    assert "Access denied" in exc_info.value.detail

def test_finetune_service_model_list():
    """测试 FinetuneService：获取模型列表"""
    config = ConfigManager()
    service = FinetuneService(config)

    # 制造一个虚拟的模型权重文件以供检测
    model_dir = config.get("storage.model_dir", "data/models")
    os.makedirs(model_dir, exist_ok=True)
    temp_model = os.path.join(model_dir, "dummy_unittest_model.onnx")
    with open(temp_model, "w") as f:
        f.write("dummy model content")

    models = service.get_model_list()
    assert len(models) > 0
    filenames = [m["filename"] for m in models]
    assert "dummy_unittest_model.onnx" in filenames

    # 清理虚拟模型权重文件
    try:
        os.remove(temp_model)
    except Exception:
        pass

def test_finetune_service_logs_and_watchdog():
    """测试 FinetuneService：日志读取及超时看门狗原子重置"""
    config = ConfigManager()
    service = FinetuneService(config)

    # 1. 测试日志读取
    logs = service.read_tail_logs(lines=10)
    assert isinstance(logs, list)

    # 2. 测试活性看门狗，制造一个非超时的状态进行读取 (不应被重置)
    from src.trainer.celery_app import write_training_status
    write_training_status({
        "status": "training",
        "current_epoch": 1,
        "total_epochs": 10,
        "loss": 0.5,
        "accuracy": 0.8,
        "val_loss": 0.4,
        "val_accuracy": 0.85,
        "message": "running",
        "save_path": "",
        "last_active_time": time.time()
    })

    status = service.check_and_reset_stale_task()
    assert status.get("status") == "training"

    # 3. 制造一个超时的状态进行读取 (应被重置为 idle)
    status_dict = {
        "status": "training",
        "current_epoch": 1,
        "total_epochs": 10,
        "loss": 0.5,
        "accuracy": 0.8,
        "val_loss": 0.4,
        "val_accuracy": 0.85,
        "message": "running",
        "save_path": "",
        "last_active_time": time.time() - 100.0  # 超期 100 秒
    }
    db = DBManager(config)
    db.set_system_status("training_status", json.dumps(status_dict, ensure_ascii=False))

    # 同步写入 Redis (如果启用/降级 Mock 存在)，规避内存缓存过期判定屏蔽了数据库的问题
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        r.set("shujucaiji:training_status", json.dumps(status_dict, ensure_ascii=False))

    status = service.check_and_reset_stale_task()
    assert status.get("status") == "idle"
    assert "watch-dog reset" in status.get("message")
