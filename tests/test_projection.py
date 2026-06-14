#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Tests for ProjectionProcessor
验证 2D-to-3D 反向几何投影计算的精度与鲁棒性。
"""
import pytest
from src.config.config_manager import ConfigManager
from src.processor.projection_processor import ProjectionProcessor

def test_projection_processor_calibration():
    """
    验证标定参数是否能够被完整且自适应地拉取
    """
    config = ConfigManager()
    processor = ProjectionProcessor(config)
    calib = processor.get_calibration_params()

    assert "T" in calib
    assert "pitch" in calib
    assert "K" in calib
    assert "groundZ" in calib

    assert isinstance(calib["T"]["x"], float)
    assert isinstance(calib["pitch"], float)
    assert isinstance(calib["K"]["fx"], float)
    assert isinstance(calib["groundZ"], float)

def test_projection_2d_to_3d_calculation():
    """
    验证对于特定的 2D BBox 中心，是否能够准确计算出符合几何规律的雷达 3D 目标坐标与尺寸
    """
    config = ConfigManager()
    processor = ProjectionProcessor(config)

    # Simulate an image-center target with the generic object label.
    res = processor.project_2d_box_to_3d(u=320.0, v=240.0, class_label="object")

    assert "box_pos" in res
    assert "box_size" in res
    assert "box_yaw" in res

    pos = res["box_pos"]
    size = res["box_size"]

    # 车辆在图像中心，则在雷达下 X 坐标应接近 0.0 (因为 fx 和 cx 刚好对应中线)
    assert abs(pos["x"]) < 2.0

    # 前向 Y 距离应该在合理的盲区与上限之间
    assert 0.5 <= pos["y"] <= 30.0

    # 质心 Z 坐标应接近地面高度 + 车辆半高
    calib = processor.get_calibration_params()
    expected_z = calib["groundZ"] + size["h"] / 2
    assert abs(pos["z"] - expected_z) < 1e-4

    # Size should come from the configured generic 3D template.
    expected_size = config.get("lidar_predictor.static_template.box_size")
    assert size == {key: float(expected_size[key]) for key in ("w", "h", "d")}


def test_projection_box_size_uses_configured_generic_template_for_unknown_label():
    config = ConfigManager()
    processor = ProjectionProcessor(config)

    res = processor.project_2d_box_to_3d(u=320.0, v=240.0, class_label="unseen_domain_label")
    expected_size = config.get("lidar_predictor.static_template.box_size")

    assert res["box_size"] == {key: float(expected_size[key]) for key in ("w", "h", "d")}

def test_projection_processor_with_db_calibration():
    config = ConfigManager()
    custom_calib = {
        "K": {"fx": 600.0, "fy": 600.0, "cx": 300.0, "cy": 200.0},
        "T": {"x": 0.5, "y": 0.2, "z": -1.0},
        "pitch": 15.0,
        "groundZ": -2.0,
    }

    class FakeDB:
        def get_image_by_id(self, image_id):
            return {"id": image_id, "calibration_params": custom_calib}

    processor = ProjectionProcessor(config, db=FakeDB())
    calib = processor.get_calibration_params(image_id=123)

    assert calib["K"]["fx"] == 600.0
    assert calib["T"]["z"] == -1.0
    assert calib["pitch"] == 15.0
    assert calib["groundZ"] == -2.0

    res = processor.project_2d_box_to_3d(u=300.0, v=200.0, class_label="object", image_id=123)
    pos = res["box_pos"]
    size = res["box_size"]

    assert abs(pos["x"] - (-0.5)) < 1e-4
    assert abs(pos["z"] - (custom_calib["groundZ"] + size["h"] / 2)) < 1e-4
