#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Unit Tests for Collaborative WebSocket Manager & ORT-Web Snap-Fitting Models
"""
import os
import warnings
import pytest
from unittest.mock import AsyncMock, MagicMock
import onnx
import onnxruntime as ort
import numpy as np

from src.config.config_manager import ConfigManager
from src.api.websocket_manager import WebSocketConnectionManager
from src.inference.export_bbox_fitter import export_default_fitter_model

@pytest.mark.anyio
async def test_websocket_collaboration_broadcast():
    """
    测试多人实时标注协作网关的 WebSocket 广播逻辑
    """
    manager = WebSocketConnectionManager()

    # 模拟两个在线的 websocket 客户端连接
    client1 = AsyncMock()
    client2 = AsyncMock()

    await manager.connect(client1)
    await manager.connect(client2)

    assert len(manager.active_connections) == 2

    # 广播协作锁定消息
    test_msg = {
        "event": "lock_bbox",
        "image_id": 99,
        "username": "UserA"
    }

    await manager.broadcast(test_msg)

    # 验证广播的分发，每个客户端都被推达了消息
    client1.send_text.assert_called_once()
    client2.send_text.assert_called_once()

    # 垃圾清理回收连接，防止对后续单元测试产生遗留污染
    manager.disconnect(client1)
    manager.disconnect(client2)
    assert len(manager.active_connections) == 0

def test_export_bbox_fitter_model_onnx(tmp_path):
    """
    测试端侧 OBB BBox Fitter ONNX 模型生成、导出及维度匹配
    """
    save_path = str(tmp_path / "bbox_fitter.onnx")

    # 执行生成导出
    with warnings.catch_warnings(record=True) as caught_warnings:
        warnings.simplefilter("always")
        res = export_default_fitter_model(save_path)

    assert caught_warnings == []
    assert res is True
    assert os.path.exists(save_path)

    exported_model = onnx.load(save_path)
    assert [item.version for item in exported_model.opset_import] == [18]

    # 用 onnxruntime 校验模型的加载以及输入输出张量结构是否正确
    session = ort.InferenceSession(save_path, providers=["CPUExecutionProvider"])

    inputs = session.get_inputs()
    assert len(inputs) == 1
    assert inputs[0].name == 'input_features'
    # 10 维点云特征输入，支持 dynamic batch (None/batch_size)
    assert inputs[0].shape[1] == 10

    outputs = session.get_outputs()
    assert len(outputs) == 1
    assert outputs[0].name == 'fitted_bbox'
    # 7 维 3D 边界框拟合结果输出，支持 dynamic batch (None/batch_size)
    assert outputs[0].shape[1] == 7

    # 推理验证
    dummy_input = np.random.randn(1, 10).astype(np.float32)
    results = session.run(['fitted_bbox'], {'input_features': dummy_input})

    assert len(results) == 1
    assert results[0].shape == (1, 7)
