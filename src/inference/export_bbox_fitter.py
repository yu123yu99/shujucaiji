#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
OBB BBox Fitter ONNX Model Exporter
"""
import os
import logging
import warnings

logger = logging.getLogger(__name__)

try:
    import torch
    import torch.nn as nn
except ImportError:
    torch = None
    logger.warning("PyTorch is not installed in the environment. Exporter will run in stub mode.")

if torch is not None:
    class BBoxFitterMLP(nn.Module):
        """
        轻量级端侧 3D 边界框拟合器 MLP 模型。
        输入为 10 维点云统计特征量：
          [cx, cy, cz, dx, dy, dz, count_ratio, var_x, var_y, var_z]
        输出为 7 维 3D 边界框拟合量：
          [x, y, z, w, l, h, yaw]
        """
        def __init__(self):
            super(BBoxFitterMLP, self).__init__()
            self.net = nn.Sequential(
                nn.Linear(10, 16),
                nn.ReLU(),
                nn.Linear(16, 16),
                nn.ReLU(),
                nn.Linear(16, 7)
            )

        def forward(self, x):
            return self.net(x)
else:
    class BBoxFitterMLP(object):
        pass

def export_default_fitter_model(save_path: str):
    """
    利用 PyTorch 导出默认的 3D 拟合器 ONNX 模型。
    """
    if torch is None:
        logger.error("Cannot export model: PyTorch is missing.")
        return False

    os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)

    try:
        model = BBoxFitterMLP()
        model.eval()

        # 构造 dummy 输入数据 (batch_size=1, feature_dim=10)
        dummy_input = torch.randn(1, 10, dtype=torch.float32)

        # 导出 ONNX 模型，限制输入输出节点命名以防硬编码
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message=r"`isinstance\(treespec, LeafSpec\)` is deprecated.*",
                category=FutureWarning,
            )
            torch.onnx.export(
                model,
                dummy_input,
                save_path,
                dynamo=True,
                verbose=False,
                export_params=True,
                opset_version=18,
                input_names=["input_features"],
                output_names=["fitted_bbox"],
                dynamic_shapes={
                    "x": {0: torch.export.Dim("batch_size")},
                },
            )
        logger.info(f"Successfully exported bbox fitter ONNX model to: {save_path}")
        return True
    except Exception as e:
        logger.error(f"Failed to export bbox fitter ONNX model: {e}")
        return False
