#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Tests for Advanced 3D features (CTRV Extrapolator, 3D IoU Calculator, SHM Diagnostics)
验证非线性卡尔曼滤波时序外推、旋转立体框 OBB 3D IoU 计算以及共享内存诊断接口的正确性。
"""
import pytest
import numpy as np
from src.config.config_manager import ConfigManager
from src.processor.kalman_ctrv_extrapolator import KalmanCtrvExtrapolator
from src.processor.iou_3d_calculator import Iou3DCalculator

def test_ctrv_extrapolator_basic():
    """
    验证 CTRV 运动外推在等速与恒定转弯率下的状态演变正确性
    """
    config = ConfigManager()
    extrapolator = KalmanCtrvExtrapolator(config)

    # 初始 3D 立体框
    initial_box = {
        "pos": {"x": 0.0, "y": 10.0, "z": -1.5},
        "size": {"w": 1.8, "h": 1.6, "d": 4.0},
        "yaw": 0.0
    }

    # 外推 3 帧，设前向速度为 1.0 m/帧，侧向速度为 0.0，角速度为 0.1 rad/帧
    results = extrapolator.extrapolate_sequence(
        initial_box=initial_box,
        steps=3,
        v_long=1.0,
        v_lat=0.0,
        yaw_rate=0.1
    )

    assert len(results) == 3
    for i, res in enumerate(results):
        assert "pos" in res
        assert "size" in res
        assert "yaw" in res

        # 偏航角应当随角速度递增 (yaw = yaw_init + yaw_rate * step)
        expected_yaw = 0.1 * (i + 1)
        assert abs(res["yaw"] - expected_yaw) < 0.02

        # Z 坐标应当保持地平面贴合
        assert abs(res["pos"]["z"] - (-1.5)) < 1e-4

def test_iou_3d_calculator_identical():
    """
    验证两个完全相同的 Oriented Bounding Box 立体框的 3D IoU 应为 1.0 (100% 重合)
    """
    calculator = Iou3DCalculator()

    box1 = {
        "pos": {"x": 1.0, "y": 2.0, "z": -0.5},
        "size": {"w": 1.8, "h": 1.6, "d": 4.0},
        "yaw": 0.3
    }

    iou = calculator.calculate_3d_iou(box1, box1)
    assert abs(iou - 1.0) < 1e-4

def test_iou_3d_calculator_no_overlap():
    """
    验证完全不相交的两个 3D 框的 IoU 应为 0.0
    """
    calculator = Iou3DCalculator()

    # box2 远在 X=50 米外
    box1 = {
        "pos": {"x": 0.0, "y": 0.0, "z": 0.0},
        "size": {"w": 2.0, "h": 2.0, "d": 2.0},
        "yaw": 0.0
    }
    box2 = {
        "pos": {"x": 50.0, "y": 0.0, "z": 0.0},
        "size": {"w": 2.0, "h": 2.0, "d": 2.0},
        "yaw": 0.0
    }

    iou = calculator.calculate_3d_iou(box1, box2)
    assert iou == 0.0

def test_iou_3d_calculator_rotated_overlap():
    """
    验证具有任意旋转偏航角的两个 3D 框的 OBB 重叠体积 IoU 计算鲁棒性
    """
    calculator = Iou3DCalculator()

    # 两个中心重合，但互相旋转 90 度的框
    box1 = {
        "pos": {"x": 0.0, "y": 0.0, "z": 0.0},
        "size": {"w": 2.0, "h": 1.0, "d": 2.0},
        "yaw": 0.0
    }
    box2 = {
        "pos": {"x": 0.0, "y": 0.0, "z": 0.0},
        "size": {"w": 2.0, "h": 1.0, "d": 2.0},
        "yaw": np.pi / 2  # 旋转 90 度
    }

    iou = calculator.calculate_3d_iou(box1, box2)
    # 两者高度相同，在 X-Y 面上是两个旋转 90 度重合的 2x2 矩形，重合部分应为 2x2 = 4 的交集
    # 这里由于 w=2.0, d=2.0，所以旋转 90 度后其实完全重合，IoU 应为 1.0
    assert abs(iou - 1.0) < 1e-4

def test_ransac_ground_segmenter():
    """
    验证 RANSAC 多扇区非线性最小二乘地表面拟合与 3D 贴地磁吸解算的准确度
    """
    from src.processor.ransac_ground_segmenter import RansacGroundSegmenter
    config = ConfigManager()
    segmenter = RansacGroundSegmenter(config)

    # 产生带坡度的三维测试点云 (俯仰倾斜 Pitch = 3.0度)
    pitch_slope_rad = 3.0 * np.pi / 180
    generated = []
    for sx in np.arange(-3.0, 3.0, 0.5):
        for sy in np.arange(-3.0, 3.0, 0.5):
            sz = -1.5 + sy * np.sin(pitch_slope_rad)
            generated.append([sx, sy, sz])

    pts_array = np.array(generated, dtype=np.float32)

    # 拟合
    res = segmenter.fit_ground_planes(pts_array)
    assert res["status"] == "success"

    # 在 (0.0, 2.0) 处解算贴地参数，车辆高度为 2.0m (半高 1.0m)
    snap = segmenter.compute_snap_params(x=0.0, y=2.0, half_h=1.0)

    # 贴地高度理论值: -1.5 + 2.0 * sin(3度) + 1.0
    expected_z = -1.5 + 2.0 * np.sin(pitch_slope_rad) + 1.0
    assert abs(snap["snap_z"] - expected_z) < 0.15
    assert abs(abs(snap["pitch_slope"]) - pitch_slope_rad) < 0.05

def test_cuda_pyramid_slicer():
    """
    验证 GPU/CPU 硬件自适应金字塔切片器的双轨运行与瓦片裁剪完备性
    """
    from src.processor.cuda_pyramid_slicer import CudaPyramidSlicer
    config = ConfigManager()
    slicer = CudaPyramidSlicer(config)

    # 模拟一张 512x512 的小图
    img = np.zeros((512, 512, 3), dtype=np.uint8)
    res = slicer.slice_image_to_tiles(img, zoom_level=2)

    assert res["status"] == "success"
    assert res["tiles_count"] == 4  # 512x512 按 256x256 切片应刚好切为 2x2 = 4 张瓦片
    assert res["width"] == 512
    assert res["height"] == 512

def test_active_learning_loop_api():
    """
    未实现真实闭环前，接口必须明确拒绝返回模拟业务结果。
    """
    from fastapi.testclient import TestClient
    from main import app

    client = TestClient(app)
    response = client.post("/api/system/active-learning-loop")

    assert response.status_code == 501
    assert "not implemented" in response.json()["detail"].lower()
