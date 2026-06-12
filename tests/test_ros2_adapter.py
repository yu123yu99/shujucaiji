#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Unit Tests for ROS2 LiDAR Integration Adapter
"""
import time
import pytest
from unittest.mock import MagicMock, patch

from src.config.config_manager import ConfigManager
from src.integration.ros2_adapter import ROS2LidarAdapter, ROS2_AVAILABLE

def test_ros2_adapter_simulation_flow():
    """
    测试 ROS2 适配器在仿真模式（Simulation Mode）下的完整回调链路与发布流程
    """
    config = ConfigManager()
    config.set("ros2.node_name", "test_sim_node")
    config.set("ros2.publish_rate_hz", 50.0) # 加快频率以缩短测试时间
    config.set("ros2.fallback_simulation", True)

    # 建立 Mock predictor
    mock_predictor = MagicMock()
    mock_predictor.predict.return_value = [
        {"label": "car", "box_pos": {"x": 1.0, "y": 2.0, "z": 0.5}, "box_size": {"w": 1.5, "h": 2.0, "d": 1.2}, "box_yaw": 0.1}
    ]

    adapter = ROS2LidarAdapter(config, predictor=mock_predictor)

    # 设置接收回调
    callback_called = []
    def on_pointcloud(points):
        callback_called.append(points)

    adapter.set_pointcloud_callback(on_pointcloud)

    # 强制在无 ROS 环境下走仿真
    with patch("src.integration.ros2_adapter.ROS2_AVAILABLE", False):
        adapter.start()
        # 等待一到两个仿真周期
        time.sleep(0.1)
        adapter.stop()

    assert len(callback_called) > 0
    assert callback_called[0].shape[1] == 4 # x, y, z, intensity
    assert mock_predictor.predict.call_count > 0

def test_ros2_adapter_mocked_ros2_publishing():
    """
    测试在具备 rclpy 的真实/模拟 ROS2 环境下的 Marker 发布行为
    """
    config = ConfigManager()
    config.set("ros2.node_name", "test_real_ros2_node")

    adapter = ROS2LidarAdapter(config)

    # Mock ROS2 相关类
    mock_node = MagicMock()
    mock_pub = MagicMock()
    adapter.node = mock_node
    adapter.marker_pub = mock_pub

    test_boxes = [
        {"label": "pedestrian", "box_pos": {"x": 0.0, "y": 1.0, "z": -0.2}, "box_size": {"w": 0.6, "h": 0.6, "d": 1.7}, "box_yaw": 0.0}
    ]

    # 强制把 ROS2_AVAILABLE 设为 True
    with patch("src.integration.ros2_adapter.ROS2_AVAILABLE", True):
        # 模拟 Marker/MarkerArray 消息类结构，防止发布时构造崩溃
        with patch("src.integration.ros2_adapter.MarkerArray") as MockMarkerArray, \
             patch("src.integration.ros2_adapter.Marker") as MockMarker:
            adapter.publish_markers(test_boxes)

    # 验证是否创建并发布了 MarkerArray 消息
    assert mock_pub.publish.call_count == 1
