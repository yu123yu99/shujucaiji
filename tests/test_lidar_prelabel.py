#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Lidar Point Cloud AI Prelabeling, Lazy-Loading & Temporal Aligner Unit Tests
- Covers:
  1. Option B: 3D bounding box prelabeling points / image_id dual-mode lazy-load
  2. Option 2: Kalman filtering and linear timestamp resampling alignment
- Verifies modular TemporalAligner, LidarPredictor and FastAPI /lidar/prelabel route
"""
import os
import sys
import pytest
import numpy as np
from fastapi.testclient import TestClient

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import app
from src.predictor.lidar_predictor import LidarPredictor
from src.processor.temporal_aligner import TemporalAligner
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager

@pytest.fixture
def client():
    return TestClient(app)

@pytest.fixture
def config():
    return ConfigManager()

def test_lidar_predictor_fallback_clustering(config):
    """
    测试 3D 雷达预测器在降级聚类算法下的正确性
    """
    predictor = LidarPredictor(config)
    
    # 模拟在三维空间中密集的点云聚类 (例如有一辆车在 x=1.0, y=3.0, z=-0.5 附近)
    car_points = []
    np.random.seed(42)
    for _ in range(50):
        dx = np.random.uniform(-0.5, 0.5)
        dy = np.random.uniform(-1.0, 1.0)
        dz = np.random.uniform(-0.5, 0.5)
        car_points.append([1.0 + dx, 3.0 + dy, -0.5 + dz, 0.9])
        
    pts_array = np.array(car_points, dtype=np.float32)
    
    # 执行预测
    predictions = predictor.predict(pts_array)
    
    assert len(predictions) > 0
    pred_box = predictions[0]
    assert "label" in pred_box
    assert pred_box["label"] in config.get("lidar_predictor.classes")
    
    # 校验 box_pos 物理中心是否大致落在 1.0, 3.0, -0.5 附近
    assert abs(pred_box["box_pos"]["x"] - 1.0) < 0.6
    assert abs(pred_box["box_pos"]["y"] - 3.0) < 0.6
    
    # 校验 box_size 的正数与物理尺寸合理性
    assert pred_box["box_size"]["w"] > 0
    assert pred_box["box_size"]["h"] > 0
    assert pred_box["box_size"]["d"] > 0

def test_lidar_prelabel_api_endpoint(client):
    """
    测试 FastAPI /api/lidar/prelabel 预标注端点 points 传输模式的正确性
    """
    points = [
        {"x": 1.0, "y": 2.0, "z": -0.5, "intensity": 0.9},
        {"x": 1.1, "y": 2.1, "z": -0.4, "intensity": 0.8},
        {"x": 0.9, "y": 1.9, "z": -0.6, "intensity": 0.95},
        {"x": 1.05, "y": 2.05, "z": -0.45, "intensity": 0.85},
    ]
    
    payload = {
        "points": points
    }
    
    response = client.post("/api/lidar/prelabel", json=payload)
    assert response.status_code == 200
    
    data = response.json()
    assert data["status"] == "success"
    assert "annotations" in data
    assert data["count"] > 0
    
    ann = data["annotations"][0]
    assert "label" in ann
    assert "box_pos" in ann
    assert isinstance(ann["box_pos"]["x"], float)
    assert isinstance(ann["box_yaw"], float)

def test_lidar_prelabel_lazy_loading_bin_endpoint(client, config):
    """
    测试 FastAPI /api/lidar/prelabel 接口的 image_id 零拷贝本地物理文件懒加载与预测闭环
    """
    db = DBManager(config)
    
    # 1. 模拟写入一张图片行，指定物理路径
    with db.session_scope() as session:
        from src.db.models import ImageModel
        session.query(ImageModel).filter_by(id=88888).delete()
        img = ImageModel(id=88888, filename="test_lazy.png", local_path="data/raw/test_lazy.png", status="unlabeled")
        session.add(img)
        
    os.makedirs("data/raw", exist_ok=True)
    
    # 2. 模拟写入对应的 float32 二进制 BIN 点云文件 ([x,y,z,i] 密集数组)
    pc_data = np.array([
        [1.0, 2.0, -0.5, 0.9],
        [1.05, 2.02, -0.48, 0.85],
        [0.98, 1.95, -0.52, 0.92]
    ], dtype=np.float32)
    
    bin_file_path = "data/raw/test_lazy.bin"
    pc_data.tofile(bin_file_path)
    
    # 3. 发送仅包含 image_id 的预标注请求
    payload = {
        "image_id": 88888
    }
    
    response = client.post("/api/lidar/prelabel", json=payload)
    assert response.status_code == 200
    
    data = response.json()
    assert data["status"] == "success"
    assert data["count"] > 0
    assert "annotations" in data
    
    # 4. 清扫测试临时文件，保证测试纯净幂等
    with db.session_scope() as session:
        session.query(ImageModel).filter_by(id=88888).delete()
    if os.path.exists(bin_file_path):
        os.remove(bin_file_path)

def test_temporal_aligner_kalman_filtering(config):
    """
    测试 TemporalAligner 的时间戳线性插值与卡尔曼滤波时序对齐重采样
    """
    aligner = TemporalAligner(config)
    
    # 1. 模拟运动小车的历史观测序列 (雷达采频为 10Hz, 时间戳分别为 1.0s 和 2.0s)
    # 车身沿着 X 轴以 1.0 m/s 的恒定速度前进
    history = [
        {"timestamp": 1.0, "x": 10.0, "y": 2.0, "z": -0.5, "yaw": 0.0},
        {"timestamp": 2.0, "x": 11.0, "y": 2.0, "z": -0.5, "yaw": 0.0}
    ]
    
    # 2. 目标插值时间戳设为 1.5s，验证时序对齐的输出
    target_t = 1.5
    
    aligned_state = aligner.align_and_smooth(history, target_t)
    
    assert aligned_state != {}
    assert "x" in aligned_state
    assert "yaw" in aligned_state
    
    # 校验插值后的 X 坐标应该非常接近 10.5m 左右，偏航角 yaw 为 0.0
    assert abs(aligned_state["x"] - 10.5) < 0.2
    assert abs(aligned_state["yaw"] - 0.0) < 1e-4
    assert "vx" in aligned_state
