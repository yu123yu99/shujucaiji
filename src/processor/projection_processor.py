#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ProjectionProcessor (跨模态 2D-to-3D 空间几何反向投影计算模块)
基于相机雷达几何标定参数 T、pitch 及内参 K，利用地平面几何约束将 2D 图像检测框反向投影至 3D 点云三维立体空间，
实现高精度的联合自动化预标注。所有标定参数完全由 ConfigManager 从配置文件中拉取，杜绝硬编码。
"""
import numpy as np
from typing import Dict, Any, Optional
from src.config.config_manager import ConfigManager
from src.runtime.dependencies import get_runtime_config

class ProjectionProcessor:
    """
    相机 2D 目标检测框向雷达 3D 点云立体空间高精度反向几何投影引擎。
    """
    def __init__(self, config_manager: Optional[ConfigManager] = None, db: Optional[Any] = None):
        self.config = config_manager if config_manager is not None else get_runtime_config()
        self.db = db

    def _coerce_box_size(self, raw_size: Dict[str, Any], source: str) -> Dict[str, float]:
        required_keys = ("w", "h", "d")
        if not isinstance(raw_size, dict) or any(key not in raw_size for key in required_keys):
            raise ValueError(f"Missing required 3D box size configuration: {source}")
        return {key: float(raw_size[key]) for key in required_keys}

    def _configured_default_box_size(self) -> Dict[str, float]:
        raw_size = self.config.get("lidar_predictor.static_template.box_size")
        return self._coerce_box_size(raw_size, "lidar_predictor.static_template.box_size")

    def _box_size_from_profile(self, profile: Dict[str, Any]) -> Optional[Dict[str, float]]:
        size_limits = profile.get("size_limits") if isinstance(profile, dict) else None
        if not isinstance(size_limits, dict):
            return None

        resolved = {}
        for key in ("w", "h", "d"):
            bounds = size_limits.get(key)
            if not isinstance(bounds, list) or len(bounds) != 2:
                return None
            lower, upper = float(bounds[0]), float(bounds[1])
            resolved[key] = (lower + upper) / 2
        return resolved

    def _get_box_size_for_label(self, class_label: str) -> Dict[str, float]:
        default_label = str(self.config.get("lidar_predictor.default_label", "object")).lower()
        normalized_label = str(class_label or default_label).lower()
        default_size = self._configured_default_box_size()

        if normalized_label == default_label:
            return default_size

        profiles = self.config.get("lidar_predictor.geometric_profiles", [])
        if isinstance(profiles, list):
            for profile in profiles:
                if str(profile.get("label", "")).lower() == normalized_label:
                    return self._box_size_from_profile(profile) or default_size

        return default_size

    def get_calibration_params(self, image_id: Optional[int] = None) -> Dict[str, Any]:
        """
        以绝对不硬编码的原则获取完整的相机与雷达标定参数。
        优先从指定的图片数据库记录中读取动态参数，无特定图片或记录为空时自适应降级到全局配置文件。
        """
        if image_id is not None and self.db is not None:
            try:
                img_info = self.db.get_image_by_id(image_id)
                if img_info and img_info.get("calibration_params"):
                    params = img_info["calibration_params"]
                    # 校验格式，确保获取到的字典包含了所有必须键值
                    if isinstance(params, dict) and "K" in params and "T" in params and "pitch" in params and "groundZ" in params:
                        return {
                            "T": {
                                "x": float(params["T"].get("x", 0.0)),
                                "y": float(params["T"].get("y", 0.3)),
                                "z": float(params["T"].get("z", -0.8))
                            },
                            "pitch": float(params.get("pitch", 12.0)),
                            "K": {
                                "fx": float(params["K"].get("fx", 520.0)),
                                "fy": float(params["K"].get("fy", 520.0)),
                                "cx": float(params["K"].get("cx", 320.0)),
                                "cy": float(params["K"].get("cy", 240.0))
                            },
                            "groundZ": float(params.get("groundZ", -1.5))
                        }
            except Exception as e:
                print(f"[ProjectionProcessor Warning] Failed to read dynamic calibration from DB for image {image_id}: {e}")

        # 读取平移向量 T
        T_x = float(self.config.get("calibration.T.x", 0.0))
        T_y = float(self.config.get("calibration.T.y", 0.3))
        T_z = float(self.config.get("calibration.T.z", -0.8))

        # 读取旋转俯仰角 pitch (单位：度)
        pitch = float(self.config.get("calibration.pitch", 12.0))

        # 读取相机内参 K
        fx = float(self.config.get("calibration.K.fx", 520.0))
        fy = float(self.config.get("calibration.K.fy", 520.0))
        cx = float(self.config.get("calibration.K.cx", 320.0))
        cy = float(self.config.get("calibration.K.cy", 240.0))

        # 读取雷达地平面高度 groundZ (雷达坐标系下 Z 轴分量)
        ground_z = float(self.config.get("calibration.groundZ", -1.5))

        return {
            "T": {"x": T_x, "y": T_y, "z": T_z},
            "pitch": pitch,
            "K": {"fx": fx, "fy": fy, "cx": cx, "cy": cy},
            "groundZ": ground_z
        }

    def project_2d_box_to_3d(self, u: float, v: float, class_label: str, image_id: Optional[int] = None) -> Dict[str, Any]:
        """
        将 2D 图像上像素中心 (u, v) 解析几何投影到 3D 雷达点云空间。

        几何约束假设：车辆在雷达坐标系下的高度（质心高度）处于特定的高度面。
        默认以 groundZ + 车辆半高 作为 3D 边界框的高度质心。

        Args:
            u (float): 2D 检测框中心的 X 像素坐标 (已归一化或基于标准尺寸 640x480 的坐标)
            v (float): 2D 检测框中心的 Y 像素坐标 (已归一化或基于标准尺寸 640x480 的坐标)
            class_label (str): Target label used to resolve a configurable generic 3D box template.
            image_id (int, optional): 图片 ID，用于动态加载其特有的标定矩阵

        Returns:
            dict: 包含 3D 标注框位置 (box_pos)、默认尺寸 (box_size) 和偏航角 (box_yaw) 的字典。
        """
        # 1. 获取标定参数
        calib = self.get_calibration_params(image_id)

        # 2. Resolve the initial 3D box size from configurable generic templates.
        size = self._get_box_size_for_label(class_label)

        # 3. 几何反投影数学计算
        # 雷达 Z 轴坐标：物体的底边贴合在 groundZ 地面上，故质心 Zc_radar = groundZ + h/2
        r_z = calib["groundZ"] + size["h"] / 2

        # Camera-LiDAR convention used by the configured calibration transform:
        # 雷达: x向右, y向前, z向上
        # 相机: x向右, y向下, z向前
        # 平移变换 yc0 = -r_z
        yc0 = -r_z

        # 计算旋转弧度
        pitch_rad = calib["pitch"] * np.pi / 180
        cos_p = np.cos(pitch_rad)
        sin_p = np.sin(pitch_rad)

        # 计算 2D 相机射线归一化坐标
        alpha = (u - calib["K"]["cx"]) / calib["K"]["fx"]
        beta = (v - calib["K"]["cy"]) / calib["K"]["fy"]

        # 解方程计算雷达 Y 坐标 (r_y)：
        # 根据 Y_camera = beta * Z_camera，代入外参公式：
        # (yc0 * cos_p - r_y * sin_p) + T_y = beta * ((yc0 * sin_p + r_y * cos_p) + T_z)
        # 可以展开求出 r_y:
        num = yc0 * cos_p + calib["T"]["y"] - beta * (yc0 * sin_p + calib["T"]["z"])
        den = sin_p + beta * cos_p

        # 防止分母为 0 导致溢出
        if abs(den) < 1e-5:
            r_y = 5.0  # 兜底前向距离 5 米
        else:
            r_y = num / den

        # 根据 r_y 计算 Z_camera，进而得出 X_camera
        z_c = (yc0 * sin_p + r_y * cos_p) + calib["T"]["z"]
        x_c = alpha * z_c

        # 计算雷达 X 坐标 (r_x)
        r_x = x_c - calib["T"]["x"]

        # 4. 返回 3D 点云空间内的坐标与默认物理尺寸
        return {
            "box_pos": {
                "x": float(np.clip(r_x, -10.0, 10.0)),
                "y": float(np.clip(r_y, 0.5, 30.0)),
                "z": float(np.clip(r_z, -3.0, 1.0))
            },
            "box_size": size,
            "box_yaw": 0.0  # 默认偏航角（车头朝向平行于 Y 轴），标注员微调即可
        }
