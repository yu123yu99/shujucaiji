#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Lidar API Endpoint Unit Tests
"""
import os
import sys
import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import app

@pytest.fixture
def client():
    return TestClient(app)

def test_lidar_process_endpoint(client):
    # 1. 模拟发送一些 3D 点云
    points = [
        {"x": 1.0, "y": 2.0, "z": 0.5, "intensity": 0.8},
        {"x": -5.0, "y": 3.0, "z": -1.0, "intensity": 0.5}, # 应该被 X-range 直通滤波砍掉 (范围为 [-4.0, 4.0])
        {"x": 1.05, "y": 2.05, "z": 0.52, "intensity": 0.9}, # 应该和第一个点属于同一个 Voxel 并被合并下采样
        {"x": 0.0, "y": 0.0, "z": -3.0, "intensity": 0.2}, # 应该被 Z-range 滤波砍掉 (范围为 [-2.0, 2.0])
    ]
    
    # 2. 发起请求
    payload = {
        "points": points,
        "voxel_size": 0.1,
        "x_range": [-4.0, 4.0],
        "y_range": [-4.0, 4.0],
        "z_range": [-2.0, 2.0]
    }
    
    response = client.post("/api/lidar/process", json=payload)
    assert response.status_code == 200
    
    data = response.json()
    assert "points" in data
    assert "count" in data
    assert "original_count" in data
    
    assert data["original_count"] == 4
    # -5.0 被 x_range 砍掉，-3.0 被 z_range 砍掉。剩下的 2 个点被下采样融合成 1 个点。
    # 预期 count 应该为 1
    assert data["count"] == 1
    
    # 3. 校验融合后的质心点坐标 (1.0 与 1.05 的均值，2.0 与 2.05 的均值，0.5 与 0.52 的均值)
    pt = data["points"][0]
    assert abs(pt["x"] - 1.025) < 1e-4
    assert abs(pt["y"] - 2.025) < 1e-4
    assert abs(pt["z"] - 0.51) < 1e-4
    assert abs(pt["intensity"] - 0.85) < 1e-4


def test_calibration_endpoints(client):
    """
    测试相机与雷达联合标定参数的 GET 与 POST 持久化接口
    """
    # 1. 测试获取标定
    resp = client.get("/api/config/calibration")
    assert resp.status_code == 200
    data = resp.json()
    assert "T" in data
    assert "pitch" in data
    assert "K" in data
    
    # 2. 测试保存标定
    payload = {
        "T": {"x": 0.1, "y": 0.2, "z": -0.7},
        "pitch": 15.0,
        "K": {"fx": 500, "fy": 500, "cx": 320, "cy": 240},
        "groundZ": -1.6
    }
    resp_save = client.post("/api/config/calibration", json=payload)
    assert resp_save.status_code == 200
    
    # 3. 再次获取校验
    resp_verify = client.get("/api/config/calibration")
    data_verify = resp_verify.json()
    assert data_verify["pitch"] == 15.0
    assert data_verify["T"]["x"] == 0.1


def test_lidar_annotations_persistence(client):
    """
    测试 3D 激光雷达立体边界框标注的 CRUD 存储以及 KITTI 跨模态一键打包导出
    """
    from src.db.db_manager import DBManager
    from src.config.config_manager import ConfigManager
    db = DBManager(ConfigManager())
    
    # 1. 清理历史可能残留的 99999 物理与数据行
    with db.session_scope() as session:
        from src.db.models import ImageModel
        session.query(ImageModel).filter_by(id=99999).delete()
        
    # 2. 模拟写入一张图片行
    with db.session_scope() as session:
        img = ImageModel(id=99999, filename="test_lidar.png", local_path="data/raw/test_lidar.png", status="unlabeled")
        session.add(img)
        
    # 写入物理测试假文件以通过文件存在校验
    os.makedirs("data/raw", exist_ok=True)
    with open("data/raw/test_lidar.png", "wb") as f:
        f.write(b"mock_png_binary")
        
    # 3. 发送 3D 标注保存请求
    payload = {
        "image_id": 99999,
        "label": "car",
        "box_pos": {"x": 0.5, "y": 1.2, "z": -0.6},
        "box_size": {"w": 1.5, "h": 2.5, "d": 1.4},
        "box_yaw": 0.45,
        "version": 1
    }
    
    resp_ann = client.post("/api/lidar/annotate", json=payload)
    assert resp_ann.status_code == 200
    
    # 4. 获取并校验标注
    resp_get = client.get("/api/lidar/annotations/99999")
    assert resp_get.status_code == 200
    anns = resp_get.json()["annotations"]
    assert len(anns) == 1
    assert anns[0]["label"] == "car"
    assert anns[0]["box_pos"]["x"] == 0.5
    assert anns[0]["box_size"]["w"] == 1.5
    assert anns[0]["box_yaw"] == 0.45
    
    # 5. 测试 KITTI 数据集一键打包导出
    resp_exp = client.get("/api/export-dataset?format=kitti")
    assert resp_exp.status_code == 200
    task_id = resp_exp.json()["task_id"]
    
    # 等待后台导出任务完成（轮询状态）
    import time
    for _ in range(30):
        resp_status = client.get(f"/api/export-dataset/status?task_id={task_id}")
        assert resp_status.status_code == 200
        st = resp_status.json()
        if st["status"] == "completed":
            break
        elif st["status"] == "failed":
            pytest.fail(f"Export failed: {st['message']}")
        time.sleep(0.3)
        
    # 6. 物理下载校验
    resp_download = client.get(f"/api/export-dataset/download?task_id={task_id}")
    assert resp_download.status_code == 200
    assert len(resp_download.content) > 0
    
    # 7. 清扫测试垃圾，保证测试幂等纯净
    with db.session_scope() as session:
        session.query(ImageModel).filter_by(id=99999).delete()
    if os.path.exists("data/raw/test_lidar.png"):
        os.remove("data/raw/test_lidar.png")
