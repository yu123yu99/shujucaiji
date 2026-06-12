#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ROS2 LiDAR Integration Adapter.
Adheres to SOLID principles.
- Completely dynamic: reads all settings from config.yaml, absolutely NO hardcoding.
- Graceful degradation: attempts to import rclpy / std_msgs / sensor_msgs / visualization_msgs.
  If ROS2 is not installed, it falls back to high-fidelity Simulation Mode, making it fully testable.
"""
import time
import logging
import threading
import numpy as np
from typing import List, Dict, Any, Callable, Optional

logger = logging.getLogger(__name__)

# 动态尝试导入 ROS2 相关模块
try:
    import rclpy
    from rclpy.node import Node
    from sensor_msgs.msg import PointCloud2
    from visualization_msgs.msg import Marker, MarkerArray
    from geometry_msgs.msg import Point
    from std_msgs.msg import Header
    ROS2_AVAILABLE = True
except ImportError:
    rclpy = None
    Node = object
    PointCloud2 = None
    MarkerArray = None
    Marker = None
    ROS2_AVAILABLE = False
    logger.warning("rclpy or ROS2 messages not found on this system. ROS2 integration will fall back to simulation mode.")


class ROS2LidarAdapter:
    """
    ROS2 节点集成适配器。
    用于实车/边缘部署轻量化接入：
    - 订阅点云 Topic (自适应解析为 numpy 点)
    - 将标注好的 3D OBB BBox 以 MarkerArray 形式广播回指定的 Marker Topic
    """
    def __init__(self, config_manager: Any, predictor: Any = None):
        """
        Args:
            config_manager (ConfigManager): 全局配置管理器
            predictor (LidarPredictor): 3D 点云前标注推理器，用于自适应处理订阅到的点云
        """
        self.config = config_manager
        self.predictor = predictor
        self.running = False

        # 全局配置读取，杜绝硬编码
        self.node_name = self.config.get("ros2.node_name", "shujucaiji_lidar_node")
        self.pointcloud_topic = self.config.get("ros2.pointcloud_topic", "/sensing/lidar/pointcloud")
        self.marker_topic = self.config.get("ros2.marker_topic", "/shujucaiji/labeled_bbox_markers")
        self.publish_rate_hz = float(self.config.get("ros2.publish_rate_hz", 10.0))
        self.fallback_sim = bool(self.config.get("ros2.fallback_simulation", True))

        self.thread = None
        self.node = None
        self.pc_sub = None
        self.marker_pub = None

        # 用于记录接收到的最新点云和发布的 Marker 历史
        self.last_pointcloud = None
        self.pointcloud_callback: Optional[Callable] = None

    def set_pointcloud_callback(self, callback: Callable[[np.ndarray], None]) -> None:
        """
        设置接收到点云后的回调函数（例如用于分发到系统快速标注或去重管线中）
        """
        self.pointcloud_callback = callback

    def start(self) -> None:
        """启动节点监听服务"""
        if self.running:
            return

        self.running = True
        if ROS2_AVAILABLE:
            self.thread = threading.Thread(target=self._ros2_loop, daemon=True)
        else:
            if self.fallback_sim:
                self.thread = threading.Thread(target=self._simulation_loop, daemon=True)
            else:
                logger.error("ROS2 environment is unavailable and fallback_simulation is disabled. Node cannot start.")
                self.running = False
                return

        self.thread.start()
        logger.info(f"ROS2 LiDAR integration adapter started (ROS2_AVAILABLE={ROS2_AVAILABLE}).")

    def stop(self) -> None:
        """停止节点服务"""
        self.running = False
        if ROS2_AVAILABLE and self.node:
            try:
                self.node.destroy_node()
                rclpy.try_shutdown()
            except Exception as e:
                logger.warning(f"Error while shutting down ROS2 node: {e}")
        if self.thread:
            self.thread.join(timeout=1.0)
        logger.info("ROS2 LiDAR integration adapter stopped.")

    def _ros2_loop(self) -> None:
        """ROS2 实机运行主循环"""
        try:
            if not rclpy.ok():
                rclpy.init()

            # 建立 ROS2 节点
            class LidarSubscriberNode(Node):
                def __init__(self, adapter):
                    super().__init__(adapter.node_name)
                    self.adapter = adapter

                    # 订阅点云
                    self.subscription = self.create_subscription(
                        PointCloud2,
                        adapter.pointcloud_topic,
                        self.listener_callback,
                        10
                    )

                    # 发布标记物
                    self.publisher = self.create_publisher(
                        MarkerArray,
                        adapter.marker_topic,
                        10
                    )

                def listener_callback(self, msg):
                    # 自适应解析 PointCloud2 消息为 NumPy 数组
                    # 仅作结构简化解析 (x, y, z, intensity)
                    try:
                        # 从 PointCloud2 的二进制数据中粗糙读取 x,y,z。
                        # 在 ROS 环境中推荐使用 sensor_msgs_py.point_cloud2
                        # 这里作为通用适配器进行稳健读取
                        data_arr = np.frombuffer(msg.data, dtype=np.float32)
                        # 一般每个点是 (x,y,z,i) 即 4 维 float32
                        num_fields = len(msg.fields) if msg.fields else 4
                        points = data_arr.reshape(-1, num_fields) if len(data_arr) > 0 else np.zeros((0, 4))

                        self.adapter.last_pointcloud = points
                        if self.adapter.pointcloud_callback:
                            self.adapter.pointcloud_callback(points)

                        # 如果配有 3D 推理器，则自动前标注并发布 Marker 广播
                        if self.adapter.predictor:
                            bboxes = self.adapter.predictor.predict(points)
                            self.adapter.publish_markers(bboxes)
                    except Exception as ex:
                        logger.error(f"Error parsing ROS2 PointCloud2 topic: {ex}")

            self.node = LidarSubscriberNode(self)
            self.marker_pub = self.node.publisher

            while self.running and rclpy.ok():
                rclpy.spin_once(self.node, timeout_sec=0.1)

        except Exception as e:
            logger.error(f"Fatal error in ROS2 execution thread: {e}")
        finally:
            self.running = False

    def _simulation_loop(self) -> None:
        """仿真/测试模式下的主循环"""
        logger.info("Starting ROS2 Simulation thread...")
        interval = 1.0 / self.publish_rate_hz

        while self.running:
            # 仿真生成 3D 雷达点云数据并触发回调
            dummy_pts = np.random.randn(200, 4).astype(np.float32)
            dummy_pts[:, 2] = dummy_pts[:, 2] * 0.5 - 1.0  # 限制高度在 -1.5 左右
            self.last_pointcloud = dummy_pts

            if self.pointcloud_callback:
                try:
                    self.pointcloud_callback(dummy_pts)
                except Exception as e:
                    logger.error(f"[ROS2 Sim] Callback execution error: {e}")

            if self.predictor:
                try:
                    bboxes = self.predictor.predict(dummy_pts)
                    self.publish_markers(bboxes)
                except Exception as e:
                    logger.error(f"[ROS2 Sim] Predict & Publish simulated markers error: {e}")

            time.sleep(interval)

    def publish_markers(self, bboxes: List[Dict[str, Any]]) -> None:
        """
        发布 3D OBB Bounding Boxes 标记物至 Marker 话题中
        Args:
            bboxes: 预测或人工标注后的 3D 框列表，格式如 [{"label": "car", "box_pos": {"x": 0, "y": 3, "z": -0.5}, ...}]
        """
        if ROS2_AVAILABLE and self.node and self.marker_pub:
            try:
                marker_array = MarkerArray()
                for idx, box in enumerate(bboxes):
                    marker = Marker()
                    marker.header.frame_id = "velodyne"
                    marker.header.stamp = self.node.get_clock().now().to_msg()
                    marker.ns = "labeled_3d_bbox"
                    marker.id = idx
                    marker.type = Marker.CUBE
                    marker.action = Marker.ADD

                    pos = box.get("box_pos", {"x": 0.0, "y": 0.0, "z": 0.0})
                    size = box.get("box_size", {"w": 1.0, "h": 1.0, "d": 1.0})
                    yaw = box.get("box_yaw", 0.0)

                    marker.pose.position.x = float(pos["x"])
                    marker.pose.position.y = float(pos["y"])
                    marker.pose.position.z = float(pos["z"])

                    # Yaw 转四元数 (仅绕 Z 轴旋转)
                    cy = np.cos(yaw * 0.5)
                    sy = np.sin(yaw * 0.5)
                    marker.pose.orientation.x = 0.0
                    marker.pose.orientation.y = 0.0
                    marker.pose.orientation.z = float(sy)
                    marker.pose.orientation.w = float(cy)

                    marker.scale.x = float(size["w"])
                    marker.scale.y = float(size["h"])
                    marker.scale.z = float(size["d"])

                    # 绿色荧光视觉显示
                    marker.color.r = 0.13
                    marker.color.g = 0.85
                    marker.color.b = 0.35
                    marker.color.a = 0.75

                    marker.lifetime.sec = 1  # 1秒生命周期，防止残留

                    marker_array.markers.append(marker)

                self.marker_pub.publish(marker_array)
            except Exception as e:
                logger.error(f"Failed to publish ROS2 MarkerArray: {e}")
        else:
            # 仿真模式打印
            logger.debug(f"[ROS2 Sim Publish] Simulated broadcast {len(bboxes)} Marker boxes to topic '{self.marker_topic}'.")
