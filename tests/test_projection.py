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

    # 模拟图像中心 (320, 240)，类别为 car
    res = processor.project_2d_box_to_3d(u=320.0, v=240.0, class_label="car")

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

    # 尺寸应匹配车辆的设定
    assert size["w"] == 1.8
    assert size["h"] == 1.6
    assert size["d"] == 4.0

def test_projection_processor_with_db_calibration(tmp_path):
    """
    验证基于具体图像 ID 进行的单图级自适应标定矩阵拉取及反向投影计算。
    """
    import os
    import shutil
    from src.db.db_manager import DBManager
    from src.config.config_manager import ConfigManager

    # 1. 建立独立的测试环境配置
    test_runs_dir = str(tmp_path)
    os.makedirs(test_runs_dir, exist_ok=True)

    config = ConfigManager()
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", os.path.join(test_runs_dir, "test_proj_database.db"))

    db = DBManager(config)

    # 2. 增加一张测试图片并为该图片设定非默认标定矩阵参数
    img_id = db.add_image(filename="calib_test.jpg", local_path="data/raw/calib_test.jpg")

    try:
        custom_calib = {
            "K": {"fx": 600.0, "fy": 600.0, "cx": 300.0, "cy": 200.0},
            "T": {"x": 0.5, "y": 0.2, "z": -1.0},
            "pitch": 15.0,
            "groundZ": -2.0
        }
        db.update_image_calibration(img_id, custom_calib)

        # 3. 校验图片级参数自适应拉取
        processor = ProjectionProcessor(config, db=db)
        calib = processor.get_calibration_params(image_id=img_id)

        assert calib["K"]["fx"] == 600.0
        assert calib["T"]["z"] == -1.0
        assert calib["pitch"] == 15.0
        assert calib["groundZ"] == -2.0

        # 4. 执行投影计算并核对结果
        res = processor.project_2d_box_to_3d(u=300.0, v=200.0, class_label="car", image_id=img_id)
        pos = res["box_pos"]
        size = res["box_size"]

        # 此时图像中心是 (300, 200)，雷达 X 应与外参负平移对齐 (即 -T.x = -0.5)
        assert abs(pos["x"] - (-0.5)) < 1e-4

        # 质心 Z 应为 groundZ + h/2 = -2.0 + 0.8 = -1.2
        assert abs(pos["z"] - (-1.2)) < 1e-4
    finally:
        # 清理测试数据与连接
        db.Session.remove()
        db.engine.dispose()
        shutil.rmtree(test_runs_dir, ignore_errors=True)
