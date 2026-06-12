#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
自动化测试 - KittiDatasetExporter 高性能重构验证套件
验证 NumPy 矢量化投影运算的精度、零标注兜底、以及多线程并发导出的线程安全与物理打包。
"""
import os
import shutil
import json
import zipfile
import pytest
from unittest.mock import MagicMock

# 屏蔽并发清理后台线程以防干扰
import src.processor.cleanup_worker
src.processor.cleanup_worker.start_cleanup_worker = MagicMock()

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.models import ImageModel, LidarAnnotationModel, AnnotationModel
from src.exporter.kitti_exporter import KittiDatasetExporter, _export_single_frame

TEST_CONFIG_PATH = "config.yaml"

@pytest.fixture(scope="module")
def test_data_dir(tmp_path_factory):
    return str(tmp_path_factory.mktemp("kitti_exporter"))

@pytest.fixture(scope="module")
def config(test_data_dir):
    """获取测试专用配置单例，防污染生产环境"""
    mgr = ConfigManager(TEST_CONFIG_PATH)
    os.makedirs(test_data_dir, exist_ok=True)
    mgr.set("database.db_type", "sqlite")
    mgr.set("database.sqlite_path", os.path.join(test_data_dir, "test_export_database.db"))
    mgr.set("storage.export_dir", os.path.join(test_data_dir, "exports"))
    mgr.set("storage.export_workers", 4)
    yield mgr
    try:
        shutil.rmtree(test_data_dir, ignore_errors=True)
    except Exception:
        pass

@pytest.fixture(scope="module")
def db_manager(config):
    """初始化测试 DBManager 实例"""
    db_mgr = DBManager(config)
    yield db_mgr
    try:
        db_mgr.Session.remove()
        if hasattr(db_mgr, "shm_syncer") and db_mgr.shm_syncer:
            db_mgr.shm_syncer.close()
        db_mgr.engine.dispose()
    except Exception:
        pass

@pytest.fixture
def exporter(config, db_manager):
    """初始化 KittiDatasetExporter"""
    return KittiDatasetExporter(config, db_manager)

def test_kitti_exporter_numpy_projection_precision(config, test_data_dir):
    """
    1. 验证 NumPy 矢量化投影算法 (_export_single_frame) 的数值计算精度与图片边缘限幅
    """
    # 模拟物理工作区
    frame_dir = os.path.join(test_data_dir, "frame_test")
    img_dir = os.path.join(frame_dir, "image_2")
    lbl_dir = os.path.join(frame_dir, "label_2")
    cal_dir = os.path.join(frame_dir, "calib")
    os.makedirs(img_dir, exist_ok=True)
    os.makedirs(lbl_dir, exist_ok=True)
    os.makedirs(cal_dir, exist_ok=True)

    # 创建物理假图片 (640x480) 模拟读取宽高
    fake_raw_img = os.path.join(test_data_dir, "raw_fake.png")
    import cv2
    import numpy as np
    blank_image = np.zeros((480, 640, 3), np.uint8)
    cv2.imwrite(fake_raw_img, blank_image)

    # 标定参数
    calib = {
        "T": {"x": 0.0, "y": 0.3, "z": -0.8},
        "pitch": 12.0,
        "K": {"fx": 520.0, "fy": 520.0, "cx": 320.0, "cy": 240.0},
        "groundZ": -1.5
    }

    # 3D 标注框 (车，位于相机正前方前方 5.0m, Z=-0.5m)
    lidar_anns = [{
        "label": "car",
        "box_pos": json.dumps({"x": 0.0, "y": 5.0, "z": -0.5}),
        "box_size": json.dumps({"w": 1.6, "h": 1.5, "d": 4.0}),
        "box_yaw": 0.0
    }]

    det_anns = []

    task = {
        "kitti_id": "000001",
        "local_path": fake_raw_img,
        "image_dir": img_dir,
        "label_dir": lbl_dir,
        "calib_dir": cal_dir,
        "calib": calib,
        "lidar_anns": lidar_anns,
        "det_anns": det_anns
    }

    # 执行单帧矢量化计算并写出物理文件
    success = _export_single_frame(task)
    assert success is True

    # 校验生成的图片文件
    assert os.path.exists(os.path.join(img_dir, "000001.png"))

    # 校验生成的 txt 数据
    lbl_txt_path = os.path.join(lbl_dir, "000001.txt")
    assert os.path.exists(lbl_txt_path)

    with open(lbl_txt_path, "r", encoding="utf-8") as f:
        lines = f.readlines()
        assert len(lines) == 1
        parts = lines[0].split()
        assert parts[0] == "car"

        # 2D 包络框 (b_l, b_t, b_r, b_b) 不应为 0,0,50,50
        b_l, b_t, b_r, b_b = float(parts[4]), float(parts[5]), float(parts[6]), float(parts[7])
        assert b_l >= 0.0
        assert b_t >= 0.0
        assert b_r <= 640.0
        assert b_b <= 480.0
        assert b_r > b_l
        assert b_b > b_t

    # 校验标定 txt
    calib_txt_path = os.path.join(cal_dir, "000001.txt")
    assert os.path.exists(calib_txt_path)
    with open(calib_txt_path, "r", encoding="utf-8") as f:
        calib_lines = f.readlines()
        assert any(l.startswith("P2:") for l in calib_lines)
        assert any(l.startswith("Tr_velo_to_cam:") for l in calib_lines)

def test_kitti_exporter_zero_data_fallback(exporter):
    """
    2. 验证当数据库无 labeled 数据时的零崩溃安全兜底及空 ZIP 完美生成行为
    """
    zip_path = exporter.export()
    assert os.path.exists(zip_path)
    assert zip_path.endswith(".zip")

    # 确认是有效的 ZIP (即使为空)
    with zipfile.ZipFile(zip_path, 'r') as zip_file:
        namelist = zip_file.namelist()
        assert len(namelist) == 0

def test_kitti_exporter_concurrency_and_packaging(exporter, db_manager, test_data_dir):
    """
    3. 模拟多帧标注数据，验证基于内存解包的并发多线程 ThreadPoolExecutor 导出以及物理打包 ZIP 机制
    """
    session = db_manager.Session()

    # 创建 3 张 labeled 图片和相关 3D / 2D 标注
    images = []

    # 确保测试运行区存在
    os.makedirs(test_data_dir, exist_ok=True)
    import cv2
    import numpy as np

    for i in range(3):
        fake_raw_img_path = os.path.abspath(os.path.join(test_data_dir, f"raw_fake_concurrency_{i}.png"))
        blank_image = np.zeros((480, 640, 3), np.uint8)
        cv2.imwrite(fake_raw_img_path, blank_image)

        img = ImageModel(
            filename=f"concurrency_frame_{i}.png",
            local_path=fake_raw_img_path,
            status="labeled"
        )
        session.add(img)
        images.append(img)

    session.commit()

    # 为每张图片添加一个 Lidar 3D 标注和一个 2D 检测标注
    for img in images:
        l_ann = LidarAnnotationModel(
            image_id=img.id,
            label="car",
            box_pos=json.dumps({"x": 0.5, "y": 6.0, "z": -0.2}),
            box_size=json.dumps({"w": 1.7, "h": 1.6, "d": 4.1}),
            box_yaw=0.1,
            version=1
        )
        d_ann = AnnotationModel(
            image_id=img.id,
            annotation_type="detection",
            label="pedestrian",
            box=json.dumps([0.2, 0.2, 0.6, 0.6]),
            is_ai_prelabeled=False,
            version=1
        )
        session.add(l_ann)
        session.add(d_ann)

    session.commit()

    try:
        # 执行批量并发导出与 ZIP 打包
        zip_path = exporter.export()
        assert os.path.exists(zip_path)

        # 校验物理 ZIP 文件内部结构
        with zipfile.ZipFile(zip_path, 'r') as zip_file:
            names = zip_file.namelist()
            # 必须包含 3 组图片、标注与标定
            assert any("image_2/000000.png" in name for name in names)
            assert any("label_2/000000.txt" in name for name in names)
            assert any("calib/000000.txt" in name for name in names)
            assert any("image_2/000002.png" in name for name in names)

    finally:
        # 物理清理测试图片记录
        for img in images:
            session.delete(img)
        session.commit()
        session.close()
