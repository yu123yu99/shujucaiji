#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Unit and Integration Tests for Inference Self-Healing and Circuit Breaker Timeout
"""
import os
import time
import pytest
import numpy as np
from unittest.mock import MagicMock, patch

from src.config.config_manager import ConfigManager
from src.inference.onnx_adapter import ONNXModelAdapter
from src.predictor.lidar_predictor import LidarPredictor
from src.inference.self_healing import InferenceSelfHealingExecutor


@pytest.fixture
def test_config():
    """
    创建一个测试专用的 ConfigManager，加载特定的超时和静态兜底模板配置
    """
    config = ConfigManager()
    # 动态写入测试配置，确保所有参数从全局配置中读取，严禁硬编码
    config.set("models.local.fallback.timeout_seconds", 0.5)
    config.set("models.local.fallback.static_template", {
        "classification": {"label": "test_fallback_class", "confidence": 0.33},
        "detection": {"label": "test_fallback_det", "confidence": 0.44, "box": [0.2, 0.2, 0.8, 0.8]}
    })
    config.set("models.local.onnx.providers", ["CUDAExecutionProvider"])

    config.set("lidar_predictor.timeout_seconds", 0.5)
    config.set("lidar_predictor.static_template", {
        "label": "test_fallback_lidar",
        "box_pos": {"x": 1.0, "y": 1.0, "z": 1.0},
        "box_size": {"w": 2.0, "h": 2.0, "d": 2.0},
        "box_yaw": 1.57,
        "confidence": 0.66
    })
    return config


def test_executor_timeout_and_exception_handling():
    """
    验证 InferenceSelfHealingExecutor 对超时和未知异常的拦截自愈与静态兜底返回
    """
    def long_running_task():
        time.sleep(1.0)
        return "success"

    def crashing_task():
        raise RuntimeError("GPU Driver Error")

    # 1. 测试超时自愈
    res_timeout = InferenceSelfHealingExecutor.execute_with_fallback(
        func=long_running_task,
        args=(),
        kwargs={},
        timeout=0.1,
        fallback_value="fallback_value",
        warning_msg="测试超时警告"
    )
    assert res_timeout == "fallback_value"

    # 2. 测试异常自愈
    res_crash = InferenceSelfHealingExecutor.execute_with_fallback(
        func=crashing_task,
        args=(),
        kwargs={},
        timeout=1.0,
        fallback_value="fallback_value",
        warning_msg="测试异常警告"
    )
    assert res_crash == "fallback_value"


def test_onnx_adapter_initialization_self_healing(test_config, tmp_path):
    """
    测试 ONNX 适配器在加载失败（例如指定的 GPU provider 不可用）时自愈降级到 CPUExecutionProvider 模式
    """
    # 模拟一个虚拟的 onnx 模型文件
    model_file = tmp_path / "dummy.onnx"
    model_file.write_text("dummy")

    with patch("onnxruntime.InferenceSession") as mock_session_cls:
        # 第一次调用模拟 GPU 驱动崩溃报错，第二次调用模拟 CPU 成功加载
        mock_session_cls.side_effect = [
            RuntimeError("CUDA_ERROR_NO_DEVICE"),
            MagicMock()
        ]

        # 实例化适配器，这会触发初始化
        adapter = ONNXModelAdapter(test_config, str(model_file), model_type="detection")

        # 验证是否尝试了两次，且最后一次是降级调用 ['CPUExecutionProvider']
        assert mock_session_cls.call_count == 2
        first_call_args = mock_session_cls.call_args_list[0]
        second_call_args = mock_session_cls.call_args_list[1]

        assert first_call_args[1]["providers"] == ["CUDAExecutionProvider"]
        assert second_call_args[1]["providers"] == ["CPUExecutionProvider"]


def test_onnx_adapter_timeout_fallback(test_config, tmp_path):
    """
    测试 ONNX 适配器在 ONNX 线程打满/CPU推理卡死时超时熔断，返回静态预测模板
    """
    model_file = tmp_path / "dummy.onnx"
    model_file.write_text("dummy")

    with patch("onnxruntime.InferenceSession") as mock_session_cls:
        mock_session = MagicMock()
        # 让 session.run 超时卡死
        def mock_run(*args, **kwargs):
            time.sleep(1.0)
            return []
        mock_session.run = mock_run
        mock_session_cls.return_value = mock_session

        adapter = ONNXModelAdapter(test_config, str(model_file), model_type="detection")

        # 模拟前处理，避免读取真实图像
        adapter._preprocess = MagicMock(return_value=(np.zeros((1, 3, 640, 640)), None, 640, 640))

        # 调用检测
        results = adapter.predict_detection("dummy_image.jpg")

        # 应该发生超时，并退化返回配置中定义的静态预测模板
        assert len(results) == 1
        assert results[0]["label"] == "test_fallback_det"
        assert results[0]["confidence"] == 0.44
        assert results[0]["box"] == [0.2, 0.2, 0.8, 0.8]


def test_lidar_predictor_initialization_self_healing(test_config):
    """
    测试 Lidar 3D 预测器在 TensorRT 加载失败时自愈降级到 ONNX CPU 模式
    """
    # 配置启用 TRT
    test_config.set("lidar_predictor.trt_enabled", True)
    test_config.set("lidar_predictor.trt_engine_path", "non_existent.engine")

    with patch("src.predictor.lidar_predictor.LidarPredictor._load_onnx_model") as mock_load_onnx:
        # 当 TRT 引擎文件不存在时，应该自动优雅降级，调用 _load_onnx_model
        predictor = LidarPredictor(test_config)
        mock_load_onnx.assert_called_once()


def test_lidar_predictor_timeout_fallback(test_config):
    """
    测试 Lidar 3D 预测器在推理超时熔断时，自动退化至静态兜底模板
    """
    # 禁用 TRT，使用 ONNX
    test_config.set("lidar_predictor.trt_enabled", False)

    with patch("src.predictor.lidar_predictor.LidarPredictor._load_onnx_model"):
        predictor = LidarPredictor(test_config)
        # 模拟让预测管道抛出超时或者卡死
        def mock_run_pipeline(*args, **kwargs):
            time.sleep(1.0)
            return []

        # 绑定 mock predict 里面的真实工作函数
        # 我们可以通过 mock 内部推理实现卡死
        predictor.session = MagicMock()
        predictor._run_onnx_inference = mock_run_pipeline

        pts = np.zeros((10, 4), dtype=np.float32)
        results = predictor.predict(pts)

        # 验证是否返回了 3D 静态目标模板
        assert len(results) == 1
        assert results[0]["label"] == "test_fallback_lidar"
        assert results[0]["box_pos"] == {"x": 1.0, "y": 1.0, "z": 1.0}
        assert results[0]["box_size"] == {"w": 2.0, "h": 2.0, "d": 2.0}
        assert results[0]["box_yaw"] == 1.57
        assert results[0]["confidence"] == 0.66
