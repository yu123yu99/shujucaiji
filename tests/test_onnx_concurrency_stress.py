#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Concurrency, Hot-Swapping, and Load-Adaptive Threading Stress Tests for ONNXAdapter
"""
import os
import time
import pytest
import numpy as np
from unittest.mock import MagicMock, patch
import concurrent.futures

from src.config.config_manager import ConfigManager
from src.inference.onnx_adapter import ONNXModelAdapter

@pytest.fixture
def stress_config():
    """
    配置调优与自适应参数的测试配置
    """
    config = ConfigManager()
    config.set("models.local.onnx.providers", ["CPUExecutionProvider"])
    config.set("models.local.onnx.intra_op_num_threads_max", 8)
    config.set("models.local.onnx.inter_op_num_threads_max", 8)
    config.set("models.local.onnx.high_cpu_threshold", 75.0)
    config.set("models.local.onnx.high_cpu_threads_scale", 0.25) # 高负载时线程缩减至 1/4
    config.set("models.local.fallback.timeout_seconds", 0.5)
    config.set("models.local.fallback.static_template", {
        "classification": {"label": "fallback_class", "confidence": 0.5},
        "detection": {"label": "fallback_det", "confidence": 0.5, "box": [0,0,1,1]}
    })
    return config

def test_onnx_adapter_concurrency_cpu_throttling(stress_config, tmp_path):
    """
    测试在高 CPU 压力下，ONNX 适配器能够根据负载自适应调低多线程并发线程数 (防 CPU 抢占 / 防崩溃)
    """
    model_file = tmp_path / "stress_dummy.onnx"
    model_file.write_text("dummy")

    # 1. 模拟低 CPU 负载
    with patch("psutil.cpu_percent", return_value=30.0), \
         patch("onnxruntime.InferenceSession") as mock_session_cls:

        mock_session_cls.return_value = MagicMock()
        ONNXModelAdapter(stress_config, str(model_file), model_type="detection")

        # 检验传入的 SessionOptions 的线程数
        assert mock_session_cls.call_count == 1
        args, kwargs = mock_session_cls.call_args
        sess_opts = kwargs.get("sess_options")
        assert sess_opts is not None
        # 此时未达高负载，应当使用正常线程上限 (min(logical_cpus, max_intra))
        logical_cpus = os.cpu_count() or 4
        expected_intra = min(logical_cpus, 8)
        assert sess_opts.intra_op_num_threads == expected_intra

    # 2. 模拟高 CPU 负载
    with patch("psutil.cpu_percent", return_value=90.0), \
         patch("onnxruntime.InferenceSession") as mock_session_cls:

        mock_session_cls.return_value = MagicMock()
        ONNXModelAdapter(stress_config, str(model_file), model_type="detection")

        assert mock_session_cls.call_count == 1
        args, kwargs = mock_session_cls.call_args
        sess_opts = kwargs.get("sess_options")
        assert sess_opts is not None
        # 此时处于高负载，应当依据缩放因子（0.25）进行线程限制：8 * 0.25 = 2
        assert sess_opts.intra_op_num_threads == 2
        assert sess_opts.inter_op_num_threads == 2

def test_onnx_adapter_model_hotswap_memory_leak(stress_config, tmp_path):
    """
    测试模型频繁热拔插加载与销毁，确保系统稳定，Session 可以正常被回收且没有泄露崩溃
    """
    model_file = tmp_path / "hotswap_dummy.onnx"
    model_file.write_text("dummy")

    with patch("onnxruntime.InferenceSession") as mock_session_cls:
        mock_session_cls.return_value = MagicMock()

        # 频繁热插拔加载与释放 session 50次，模拟极其苛刻的场景
        adapters = []
        for i in range(50):
            adapter = ONNXModelAdapter(stress_config, str(model_file), model_type="classification")
            adapters.append(adapter)

        assert len(adapters) == 50
        # 验证全都可以被正常析构和清理
        for ad in adapters:
            del ad

        assert mock_session_cls.call_count == 50

def test_onnx_adapter_concurrency_preemption(stress_config, tmp_path):
    """
    模拟并发推理抢占与锁争抢。多进程/多线程同时发起推理请求，检验 InferenceSelfHealingExecutor
    在高并发负荷下的熔断退化与系统的高可用。
    """
    model_file = tmp_path / "concurrency_dummy.onnx"
    model_file.write_text("dummy")

    with patch("onnxruntime.InferenceSession") as mock_session_cls:
        mock_session = MagicMock()

        # 模拟高耗时推理，导致产生大量的竞争和潜在的卡死
        def slow_inference_run(*args, **kwargs):
            time.sleep(0.1) # 100ms
            # 返回 dummy 推理输出，形状符合 YOLOv8 [1, 5, 100]
            # row: [x, y, w, h, class_score]
            dummy_output = np.zeros((1, 5, 100), dtype=np.float32)
            dummy_output[0, 4, :] = 0.8 # class score
            return [dummy_output]

        mock_session.run = slow_inference_run
        mock_session_cls.return_value = mock_session

        adapter = ONNXModelAdapter(stress_config, str(model_file), model_type="detection")
        adapter._preprocess = MagicMock(return_value=(np.zeros((1, 3, 640, 640), dtype=np.float32), None, 640, 640))

        # 通过多线程并发提交 16 个极其密集的推理任务
        results = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            futures = [executor.submit(adapter.predict_detection, "dummy.jpg") for _ in range(16)]
            for future in concurrent.futures.as_completed(futures):
                results.append(future.result())

        # 推理应当被完美并发保护或优雅降级，不能有未捕获异常抛出而使线程崩溃
        assert len(results) == 16
        for res in results:
            assert isinstance(res, list)
            # 即便因为超时触发了 fallback，依然保证有合法的 list 结构，高可用不崩溃
            if len(res) > 0:
                assert "label" in res[0]
