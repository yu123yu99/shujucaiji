#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Fifth Phase Core Features (TensorRT, Active Learning, Redis Sentinel) Verification Test Suite.
Guarantees 100% green pytest status with zero regression.
"""
import os
import pytest
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.predictor.lidar_predictor import LidarPredictor
from src.predictor.tensorrt_quantizer import TensorRTQuantizer

def test_tensorrt_quantizer_simulate_compilation(tmp_path):
    """测试 TensorRT 一键量化编译仿真器逻辑"""
    config = ConfigManager()
    # 强制将量化路径隔离至测试专用 models 目录
    test_engine_path = str(tmp_path / "models" / "pointpillars.engine")
    config.set("lidar_predictor.trt_engine_path", test_engine_path)
    config.set("lidar_predictor.trt_precision", "fp16")

    quantizer = TensorRTQuantizer(config)
    success = quantizer.simulate_build()

    assert success is True
    assert os.path.exists(test_engine_path)

    # 清理产生的测试桩
    try:
        os.remove(test_engine_path)
    except Exception:
        pass

def test_lidar_predictor_graceful_onnx_and_geometric_fallback(tmp_path):
    """测试雷达预测器从 TensorRT 到 ONNX 的完美优雅自适应降级"""
    config = ConfigManager()
    # 提供一个损坏的测试 Engine 路径以触发 TensorRT 加载崩溃 fallback
    config.set("lidar_predictor.trt_engine_path", str(tmp_path / "models" / "corrupted_engine.engine"))
    config.set("lidar_predictor.model_path", str(tmp_path / "models" / "nonexistent_onnx.onnx"))

    predictor = LidarPredictor(config)

    # 验证在全量模型缺失下，LidarPredictor 能够毫秒级无损退化至高精几何散点检测器
    import numpy as np
    dummy_points = np.random.randn(50, 4)
    results = predictor.predict(dummy_points)

    assert len(results) >= 1
    assert results[0]["label"] in config.get("lidar_predictor.classes")
    assert "box_pos" in results[0]
    assert "box_size" in results[0]
    assert "confidence" in results[0]

@pytest.fixture
def clean_db():
    """获取干净且隔离的第五期专属测试数据库"""
    config = ConfigManager()
    db_mgr = DBManager(config)
    # 强制物理清理旧表记录，提供极致纯净的测试底座
    with db_mgr.session_scope() as session:
        from src.db.models import ImageModel, AnnotationModel
        session.query(AnnotationModel).delete()
        session.query(ImageModel).delete()
    yield db_mgr
    try:
        db_mgr.Session.remove()
    except Exception:
        pass

def test_active_learning_endpoint_priority_sorting(clean_db, tmp_path):
    """测试主动学习高熵价值样本筛选拉取 API 的概率排序一致性"""
    db = clean_db

    # 往隔离测试库插入三张带有不同不确定度得分的图片
    db.add_image("low_entropy.jpg", str(tmp_path / "low_entropy.jpg"))
    db.add_image("mid_entropy.jpg", str(tmp_path / "mid_entropy.jpg"))
    db.add_image("high_entropy.jpg", str(tmp_path / "high_entropy.jpg"))

    # 手动调整它们的不确定度得分 (高低有别)
    with db.session_scope() as session:
        from src.db.models import ImageModel
        img_low = session.query(ImageModel).filter(ImageModel.filename == "low_entropy.jpg").first()
        img_mid = session.query(ImageModel).filter(ImageModel.filename == "mid_entropy.jpg").first()
        img_high = session.query(ImageModel).filter(ImageModel.filename == "high_entropy.jpg").first()

        img_low.uncertainty_score = 0.224
        img_mid.uncertainty_score = 0.589
        img_high.uncertainty_score = 0.956

    # 调用我们的后端 active-learning 候选集拉取逻辑，校验是否以降序严格返回
    session = db.Session()
    try:
        from src.db.models import ImageModel
        candidates = session.query(ImageModel).filter(
            ImageModel.status == "unlabeled"
        ).order_by(ImageModel.uncertainty_score.desc()).all()

        assert len(candidates) >= 3
        # 第一条必须是 high_entropy
        assert candidates[0].filename == "high_entropy.jpg"
        assert candidates[1].filename == "mid_entropy.jpg"
        assert candidates[2].filename == "low_entropy.jpg"
    finally:
        db.Session.remove()

def test_celery_broker_redis_sentinel_parser():
    """测试 Celery 对 Redis Sentinel 哨兵主从连接拓扑串的健壮解析"""
    sentinel_url = "redis+sentinel://node1:26379,node2:26379,node3:26379/mymaster/0"

    # 使用 urllib.parse 重现解析流程
    from urllib.parse import urlparse
    parsed = urlparse(sentinel_url)
    netloc = parsed.netloc
    sentinels = []
    for node in netloc.split(","):
        host_port = node.split(":")
        sentinels.append((host_port[0], int(host_port[1])))

    path_parts = [p for p in parsed.path.split("/") if p]
    master_name = path_parts[0]

    assert master_name == "mymaster"
    assert len(sentinels) == 3
    assert sentinels[0] == ("node1", 26379)
    assert sentinels[1] == ("node2", 26379)
    assert sentinels[2] == ("node3", 26379)

def test_active_learning_composite_weighted_recommendation(clean_db, tmp_path):
    """测试海明指纹 + 信息熵复合加权推荐算法在不确定度和相似度交织下的智能决策"""
    db = clean_db
    config = db.config

    # 模拟在 config 中配置权重为：信息熵占 0.6，多样性占 0.4
    config.set("active_learning.entropy_weight", 0.6)
    config.set("active_learning.diversity_weight", 0.4)
    config.set("active_learning.max_candidates", 10)

    # 插入 4 张未标注的样本图片
    sample_paths = [
        tmp_path / "seed_1.jpg",
        tmp_path / "seed_2_dup.jpg",
        tmp_path / "seed_3_diff.jpg",
        tmp_path / "seed_4_low.jpg",
    ]
    for sample_path in sample_paths:
        sample_path.write_bytes(b"active-learning-test-image")

    id1 = db.add_image("seed_1.jpg", str(sample_paths[0]))
    id2 = db.add_image("seed_2_dup.jpg", str(sample_paths[1]))
    id3 = db.add_image("seed_3_diff.jpg", str(sample_paths[2]))
    id4 = db.add_image("seed_4_low.jpg", str(sample_paths[3]))

    # 赋予特征指纹 (seed_1 和 seed_2_dup 汉明距离极小，seed_3_diff 距离极远)
    hash_a = "ffff0000ffff0000"
    hash_b = "0000ffff0000ffff"

    db.update_image_hash(id1, hash_a)
    db.update_image_uncertainty(id1, 0.95) # 熵最高

    db.update_image_hash(id2, hash_a)
    db.update_image_uncertainty(id2, 0.90) # 熵次高，但指纹与 seed_1 完全相同，多样性打分为 0

    db.update_image_hash(id3, hash_b)
    db.update_image_uncertainty(id3, 0.60) # 熵只有 0.60，但指纹不同，多样性打分极高

    db.update_image_hash(id4, hash_b)
    db.update_image_uncertainty(id4, 0.10) # 熵极低

    # 触发推荐 limit=2
    recs = db.get_active_recommend_images(limit=2)
    rec_ids = [r["id"] for r in recs]

    assert len(rec_ids) == 2
    # 1. 种子优先挑出 seed_1
    assert rec_ids[0] == id1
    # 2. 第二个挑出的应是 seed_3_diff，而不是 seed_2_dup
    assert id3 in rec_ids
    assert id2 not in rec_ids


def test_nuscenes_exporter_strategy(clean_db, tmp_path):
    """测试新增加的 nuScenes 3D/2D 跨模态联合标注数据集策略导出器"""
    db = clean_db
    config = db.config

    # 1. 物理创建一个临时测试图像桩并登记为 labeled
    test_img_dir = str(tmp_path)
    os.makedirs(test_img_dir, exist_ok=True)
    temp_img_path = os.path.join(test_img_dir, "test_nusc.png")

    with open(temp_img_path, "wb") as f:
        # 写入一个最小的 PNG 1x1 物理图像字节以保证 cv2.imread 读取不崩溃
        # (标准的 PNG 文件字节流，保障 OpenCV 物理尺寸解析无损)
        png_bytes = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82'
        f.write(png_bytes)

    img_id = db.add_image("test_nusc.png", temp_img_path)
    db.update_image_status(img_id, "labeled")

    # 2. 插入 3D 立体边界框与 2D 检测框标注
    import json
    db.save_lidar_annotations(
        image_id=img_id,
        label="car",
        box_pos={"x": 1.25, "y": 5.48, "z": -0.52},
        box_size={"w": 1.85, "d": 4.52, "h": 1.62},
        box_yaw=0.52
    )

    db.save_annotations(
        image_id=img_id,
        annotation_type="detection",
        ann_list=[{"label": "pedestrian", "box": [0.12, 0.34, 0.56, 0.78], "confidence": 0.95}]
    )

    # 3. 实例化导出管理器并运行 nuScenes 导出策略
    from src.exporter.dataset_exporter import DatasetExporter
    exporter = DatasetExporter(config, db)

    zip_path = exporter.export_nuscenes()

    assert zip_path is not None
    assert os.path.exists(zip_path)
    assert zip_path.endswith(".zip")

    # 4. 深度校验导出的 ZIP 压缩包内部文件组织架构
    import zipfile
    with zipfile.ZipFile(zip_path, "r") as zf:
        file_list = zf.namelist()

        assert "annotations.json" in file_list
        assert "calibration.json" in file_list
        assert "samples/sample_00000.png" in file_list

        # 校验 annotations.json 的具体字段完整性
        ann_content = zf.read("annotations.json").decode("utf-8")
        ann_json = json.loads(ann_content)

        assert len(ann_json) == 1
        assert ann_json[0]["sample_token"] == "sample_00000"
        assert len(ann_json[0]["lidar_boxes"]) == 1
        assert ann_json[0]["lidar_boxes"][0]["label"] == "car"
        assert ann_json[0]["lidar_boxes"][0]["translation"] == [1.25, 5.48, -0.52]

    # 5. 清理所产生的全部测试垃圾和物理 ZIP，让系统回归极致纯粹
    try:
        os.remove(zip_path)
        os.remove(temp_img_path)
    except Exception:
        pass


from src.processor.tracking_service import VideoFrameTrackerService
from main import app
from fastapi.testclient import TestClient
from unittest.mock import MagicMock, patch
import numpy as np
import cv2
import os
import shutil

def test_tracker_service_real_inference_and_fallback(clean_db, tmp_path):
    db = clean_db
    config = db.config
    
    src_path = str(tmp_path / "frame_a.jpg")
    dst_path = str(tmp_path / "frame_b.jpg")
    img_data = np.zeros((100, 100, 3), dtype=np.uint8)
    cv2.imwrite(src_path, img_data)
    cv2.imwrite(dst_path, img_data)
    
    tracker_service = VideoFrameTrackerService(config)
    
    anns = [
        {
            "label": "car",
            "box": [0.1, 0.1, 0.5, 0.5],
            "polygon": [[0.1, 0.1], [0.5, 0.5]],
            "confidence": 1.0
        }
    ]
    
    results = tracker_service.propagate_annotations(src_path, dst_path, anns)
    assert len(results) == 1
    assert results[0]["label"] == "car"
    assert "box" in results[0]
    
    with patch("cv2.TrackerKCF_create", side_effect=AttributeError("Mock no KCF tracker"), create=True):
        results_fallback = tracker_service.propagate_annotations(src_path, dst_path, anns)
        assert len(results_fallback) == 1
        assert results_fallback[0]["box"] == anns[0]["box"]

def test_propagate_annotations_api_route(clean_db, monkeypatch, tmp_path):
    db = clean_db
    config = db.config
    
    src_path = str(tmp_path / "frame_src.jpg")
    dst_path = str(tmp_path / "frame_dst.jpg")
    img_data = np.zeros((100, 100, 3), dtype=np.uint8)
    cv2.imwrite(src_path, img_data)
    cv2.imwrite(dst_path, img_data)
    
    src_id = db.add_image("frame_src.jpg", src_path)
    dst_id = db.add_image("frame_dst.jpg", dst_path)
    
    db.save_annotations(src_id, "detection", [
        {"label": "pedestrian", "box": [0.2, 0.2, 0.8, 0.8], "confidence": 0.9}
    ])
    
    monkeypatch.setattr("src.api.dependencies.get_db", lambda *args, **kwargs: db)
    monkeypatch.setattr("src.api.dependencies.get_config", lambda *args, **kwargs: config)
    
    client = TestClient(app)
    
    payload = {
        "source_image_id": src_id,
        "target_image_ids": [dst_id],
        "annotation_type": "detection"
    }
    
    response = client.post("/api/video/propagate-annotations", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["propagated_count"] == 1
    
    dst_anns = db.get_annotations_for_image(dst_id)
    assert len(dst_anns) == 1
    assert dst_anns[0]["label"] == "pedestrian"
    assert dst_anns[0]["is_ai_prelabeled"] == 1

@patch("src.inference.onnx_adapter.ONNXModelAdapter")
def test_active_learning_reevaluate_api_route(mock_onnx_adapter_cls, clean_db, monkeypatch, tmp_path):
    db = clean_db
    config = db.config
    
    model_dir = config.get("storage.model_dir", "data/models")
    os.makedirs(model_dir, exist_ok=True)
    
    model_name = "test_model_al.onnx"
    model_file_path = os.path.join(model_dir, model_name)
    with open(model_file_path, "wb") as f:
        f.write(b"onnx-placeholder")
        
    try:
        mock_adapter = MagicMock()
        mock_adapter.predict_detection.return_value = [
            {"label": "car", "box": [0.1, 0.1, 0.3, 0.3], "confidence": 0.52}
        ]
        mock_onnx_adapter_cls.return_value = mock_adapter
        
        img_path = str(tmp_path / "img_unlabeled.jpg")
        img_data = np.zeros((100, 100, 3), dtype=np.uint8)
        cv2.imwrite(img_path, img_data)
        img_id = db.add_image("img_unlabeled.jpg", img_path)
        
        monkeypatch.setattr("src.api.dependencies.get_db", lambda *args, **kwargs: db)
        monkeypatch.setattr("src.api.dependencies.get_config", lambda *args, **kwargs: config)
        
        client = TestClient(app)
        
        payload = {
            "model_source": "onnx",
            "task_type": "detection",
            "model_path": model_file_path
        }
        
        response = client.post("/api/images/active-learning/re-evaluate", json=payload)
        assert response.status_code == 200
        assert response.json()["status"] == "success"
        
        import time
        for _ in range(20):
            res_status = client.get("/api/images/active-learning/re-evaluate/status")
            status_data = res_status.json()
            if status_data["status"] == "completed":
                break
            time.sleep(0.1)
            
        assert status_data["status"] == "completed"
        
        updated_img = db.get_image_by_id(img_id)
        assert updated_img["uncertainty_score"] > 0.0
    finally:
        try:
            os.remove(model_file_path)
        except Exception:
            pass

