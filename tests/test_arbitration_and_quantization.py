#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Unit Tests for Consensus Arbitration and Dynamic Model Quantization Pipeline
"""
import os
import pytest
from unittest.mock import MagicMock, patch
from src.config.config_manager import ConfigManager
from src.processor.consensus_service import ConsensusEvaluator
from src.trainer.quantizer import ONNXModelQuantizer


@pytest.fixture
def mock_config():
    config = ConfigManager()
    config.set("training.consensus_iou_threshold", 0.7)
    return config


def test_consensus_arbitration_average_strategy(mock_config):
    """
    测试标注共识仲裁：通过 average 策略融合两组标注
    """
    evaluator = ConsensusEvaluator(mock_config)

    # 模拟两组 2D 目标检测标注
    anns_v1 = [
        {"label": "car", "box": [0.1, 0.1, 0.5, 0.5], "confidence": 0.9, "is_ai": False}, # 匹配框
        {"label": "pedestrian", "box": [0.6, 0.6, 0.8, 0.8], "confidence": 0.8, "is_ai": False} # 仅 v1 拥有
    ]

    anns_v2 = [
        {"label": "car", "box": [0.12, 0.12, 0.52, 0.52], "confidence": 0.8, "is_ai": True}, # 匹配框
        {"label": "cyclist", "box": [0.0, 0.0, 0.2, 0.2], "confidence": 0.7, "is_ai": False} # 仅 v2 拥有
    ]

    # 执行合并
    resolved = evaluator.resolve_consensus(anns_v1, anns_v2, strategy="average")

    # 我们期望合并结果包含：
    # 1. 匹配的 "car" 框，坐标取平均：[(0.1+0.12)/2, (0.1+0.12)/2, (0.5+0.52)/2, (0.5+0.52)/2] = [0.11, 0.11, 0.51, 0.51]
    #    且置信度取平均：(0.9+0.8)/2 = 0.85
    # 2. 独有的 "pedestrian" 框 (并集)
    # 3. 独有的 "cyclist" 框 (并集)
    assert len(resolved) == 3

    car_match = [ann for ann in resolved if ann["label"] == "car"][0]
    assert pytest.approx(car_match["box"][0]) == 0.11
    assert pytest.approx(car_match["box"][2]) == 0.51
    assert pytest.approx(car_match["confidence"]) == 0.85

    ped_match = [ann for ann in resolved if ann["label"] == "pedestrian"][0]
    assert ped_match["box"] == [0.6, 0.6, 0.8, 0.8]

    cyc_match = [ann for ann in resolved if ann["label"] == "cyclist"][0]
    assert cyc_match["box"] == [0.0, 0.0, 0.2, 0.2]


def test_onnx_quantization_pipeline(mock_config, tmp_path):
    """
    测试 ONNX 动态 INT8 量化编译与体积压缩率计算
    """
    dummy_model = tmp_path / "model.onnx"
    # 写入足够的数据（重复 100000 次），使其大小接近 3MB，防止精度 round(..., 2) 变为 0.0
    dummy_model.write_text("DUMMY_ONNX_MODEL_CONTENT_FP32" * 100000)

    output_model = tmp_path / "model_quant.onnx"

    quantizer = ONNXModelQuantizer(mock_config)

    # mock quantize_dynamic 以防止依赖库的 C++ 库没有在单元测试环境加载
    with patch("onnxruntime.quantization.quantize_dynamic") as mock_quantize_func:
        # 模拟生成量化文件，大小为原文件的一半
        def side_effect_quantize(model_input, model_output, weight_type):
            with open(model_output, "w") as f:
                f.write("DUMMY_ONNX_MODEL_CONTENT_FP32" * 50000)

        mock_quantize_func.side_effect = side_effect_quantize

        res = quantizer.quantize_dynamic(str(dummy_model), str(output_model))

        assert res["status"] == "success"
        assert res["compression_ratio_pct"] == 50.0 # 恰好一半
        assert res["original_size_mb"] > 0.0
        assert res["quantized_size_mb"] > 0.0


def test_quantization_precision_decay_evaluation(mock_config):
    """
    测试评估量化后的速度提升百分比与精度一致性跌落百分比
    """
    import time
    quantizer = ONNXModelQuantizer(mock_config)

    # 模拟原始模型与量化模型的推理适配器
    orig_adapter = MagicMock()
    orig_adapter.model_type = "detection"

    # 用 side_effect 模拟 FP32 耗时大（50ms）
    def mock_orig_predict(img):
        time.sleep(0.05)
        return [{"label": "car", "box": [0.1, 0.1, 0.5, 0.5], "confidence": 0.9}]
    orig_adapter.predict_detection.side_effect = mock_orig_predict

    quant_adapter = MagicMock()
    quant_adapter.model_type = "detection"

    # 用 side_effect 模拟 INT8 耗时小（20ms）
    def mock_quant_predict(img):
        time.sleep(0.02)
        return [{"label": "car", "box": [0.11, 0.11, 0.51, 0.51], "confidence": 0.85}]
    quant_adapter.predict_detection.side_effect = mock_quant_predict

    # 模拟评估图像列表
    images = ["test_image1.jpg", "test_image2.jpg"]

    # 执行评估
    with patch("os.path.exists", return_value=True):
        report = quantizer.evaluate_quantization_decay(orig_adapter, quant_adapter, images)

        # 验证性能是否有提升
        assert report["avg_speedup_pct"] > 0.0
        # 由于 box 略有偏差，其一致性 IoU 重合度低于 1.0，因此精度会有轻微跌落百分比
        assert report["precision_decay_pct"] >= 0.0
        assert report["original_avg_ms"] >= 0.0
        assert report["quantized_avg_ms"] >= 0.0


def test_quantize_endpoint_with_empty_test_images():
    """
    测试 /models/quantize 端点在 test_image_ids 为空时的自适应处理
    """
    from fastapi.testclient import TestClient
    from main import app
    from src.config.config_manager import ConfigManager

    client = TestClient(app)
    config = ConfigManager()
    model_dir = config.get("storage.model_dir", "data/models")
    model_path = os.path.join(model_dir, "pointpillars.onnx")

    # 模拟 onnx 动态量化和模型加载，避免实际去量化一个不存在的文件
    from unittest.mock import MagicMock
    mock_query = MagicMock()
    mock_image = MagicMock()
    mock_image.local_path = "dummy_image.jpg"
    mock_query.return_value.filter.return_value.limit.return_value.all.return_value = [mock_image]
    mock_query.return_value.limit.return_value.all.return_value = [mock_image]

    with patch("src.trainer.quantizer.ONNXModelQuantizer.quantize_dynamic") as mock_quantize, \
         patch("src.inference.onnx_adapter.ONNXModelAdapter") as mock_adapter, \
         patch("src.trainer.quantizer.ONNXModelQuantizer.evaluate_quantization_decay") as mock_evaluate, \
         patch("sqlalchemy.orm.Session.query", mock_query), \
         patch("os.path.exists", return_value=True):

        mock_quantize.return_value = {
            "status": "success",
            "original_size_mb": 10.0,
            "quantized_size_mb": 3.0,
            "compression_ratio_pct": 70.0,
            "elapsed_seconds": 1.5,
            "output_path": "dummy_quant.onnx"
        }

        mock_evaluate.return_value = {
            "avg_speedup_pct": 40.0,
            "precision_decay_pct": 2.0,
            "original_avg_ms": 20.0,
            "quantized_avg_ms": 12.0
        }

        # 故意传空 test_image_ids，测试后端的自适应样本获取逻辑
        response = client.post(
            "/api/models/quantize",
            json={
                "model_path": model_path,
                "task_type": "detection",
                "test_image_ids": []
            }
        )

        if response.status_code != 200:
            print("RESPONSE ERROR:", response.status_code, response.text)
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["quantization_info"]["compression_ratio_pct"] == 70.0
        assert data["evaluation_report"]["avg_speedup_pct"] == 40.0
