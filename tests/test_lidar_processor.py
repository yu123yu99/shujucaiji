#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
LidarProcessor 3D点云算子单元测试套件
"""
import os
import sys
import numpy as np
import pytest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.processor.lidar_processor import LidarProcessor


def test_passthrough_filter():
    # 1. 模拟生成 1000 个随机点云，坐标范围为 [-10, 10]
    np.random.seed(42)
    xyz = np.random.uniform(-10.0, 10.0, (1000, 3))
    # 附带一列反射强度通道
    intensity = np.random.uniform(0.0, 1.0, (1000, 1))
    points = np.hstack([xyz, intensity])

    # 2. 直通滤波测试：只保留 x ∈ [-2.0, 2.0] 且 y ∈ [-5.0, 5.0] 且 z ∈ [-1.0, 3.0] 的点
    x_range = (-2.0, 2.0)
    y_range = (-5.0, 5.0)
    z_range = (-1.0, 3.0)

    filtered = LidarProcessor.passthrough_filter(
        points, x_range=x_range, y_range=y_range, z_range=z_range
    )

    # 3. 校验直通滤波范围
    assert len(filtered) < len(points)
    assert np.all(filtered[:, 0] >= -2.0) & np.all(filtered[:, 0] <= 2.0)
    assert np.all(filtered[:, 1] >= -5.0) & np.all(filtered[:, 1] <= 5.0)
    assert np.all(filtered[:, 2] >= -1.0) & np.all(filtered[:, 2] <= 3.0)
    print(f"Pass-through filter test passed. Total points filtered: {len(points)} -> {len(filtered)}")


def test_voxel_downsample():
    # 1. 模拟生成 2000 个聚集在较小空间的点，以模拟体素网格高密集度
    np.random.seed(42)
    # 模拟在 (-1, 1) 之间的密集三维点云
    points = np.random.uniform(-1.0, 1.0, (2000, 4))

    # 2. 执行边长为 0.2m 的体素下采样 (Voxel size = 0.2)
    voxel_size = 0.2
    downsampled = LidarProcessor.voxel_downsample(points, voxel_size)

    # 3. 校验下采样效果与合理性
    assert len(downsampled) < len(points)
    assert len(downsampled) > 0
    # 空间极限界限应该依然在 (-1, 1) 附近
    assert np.all(downsampled[:, 0] >= -1.1) & np.all(downsampled[:, 0] <= 1.1)
    
    # 校验极限无边界状态
    empty_points = np.zeros((0, 4))
    empty_result = LidarProcessor.voxel_downsample(empty_points, voxel_size)
    assert len(empty_result) == 0
    print(f"Voxel downsampling test passed. Total points downsampled: {len(points)} -> {len(downsampled)}")
