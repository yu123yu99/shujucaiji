#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
SOLID Model Optimization & Quantization Pipeline
- SRP: Handles only ONNX dynamic/static INT8 quantization and precision decay evaluations.
- OCP: Easy to register new quantization strategies for different model architectures.
"""
import os
import time
import logging
import numpy as np
from typing import Dict, Any, List
from src.config.config_manager import ConfigManager

logger = logging.getLogger(__name__)

class ONNXModelQuantizer:
    """
    ONNX 模型一键式 INT8 动态量化与精度评估工具
    """
    def __init__(self, config: ConfigManager):
        self.config = config

    def quantize_dynamic(self, model_path: str, output_path: str) -> Dict[str, Any]:
        """
        对 ONNX 模型执行一键动态量化，支持将 FP32 量化为 INT8
        """
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Source ONNX model not found at '{model_path}'")

        try:
            from onnxruntime.quantization import quantize_dynamic, QuantType
        except ImportError as e:
            logger.error("onnxruntime-quantization package is not installed. Please run: pip install onnxruntime-quantization")
            raise ImportError("onnxruntime-quantization is required for this pipeline.") from e

        logger.info(f"Starting dynamic quantization for model '{model_path}'...")
        start_time = time.time()

        try:
            weight_type_str = self.config.get("quantization.weight_type", "QUInt8")
            if weight_type_str == "QInt8":
                w_type = QuantType.QInt8
            else:
                w_type = QuantType.QUInt8

            # 执行量化
            quantize_dynamic(
                model_input=model_path,
                model_output=output_path,
                weight_type=w_type
            )
            elapsed = time.time() - start_time

            # 计算体积压缩率
            orig_size = os.path.getsize(model_path)
            quant_size = os.path.getsize(output_path)
            compression_ratio = round((1.0 - quant_size / orig_size) * 100.0, 2)

            logger.info(f"Quantization completed successfully in {elapsed:.2f}s. Compression ratio: {compression_ratio}%")
            return {
                "status": "success",
                "original_size_mb": round(orig_size / (1024 * 1024), 2),
                "quantized_size_mb": round(quant_size / (1024 * 1024), 2),
                "compression_ratio_pct": compression_ratio,
                "elapsed_seconds": round(elapsed, 2),
                "output_path": output_path
            }
        except Exception as e:
            logger.error(f"Quantization failed with exception: {e}")
            return {
                "status": "error",
                "message": str(e)
            }

    def evaluate_quantization_decay(
        self,
        original_adapter: Any,
        quantized_adapter: Any,
        eval_images: List[str]
    ) -> Dict[str, Any]:
        """
        自动评估量化前后的耗时缩减与精度跌落（支持分类 Accuracy 或检测框偏差比对）
        为用户提供科学的量化精度评估报告
        """
        if not eval_images:
            return {
                "avg_speedup_pct": 0.0,
                "precision_decay_pct": 0.0,
                "original_avg_ms": 0.0,
                "quantized_avg_ms": 0.0
            }

        orig_times = []
        quant_times = []
        similarity_scores = []

        for img_path in eval_images:
            if not os.path.exists(img_path):
                continue

            # 1. 评估原始模型
            t0 = time.perf_counter()
            if original_adapter.model_type == "classification":
                res_orig = original_adapter.predict_classification(img_path)
            else:
                res_orig = original_adapter.predict_detection(img_path)
            orig_times.append((time.perf_counter() - t0) * 1000.0) # ms

            # 2. 评估量化后模型
            t1 = time.perf_counter()
            if quantized_adapter.model_type == "classification":
                res_quant = quantized_adapter.predict_classification(img_path)
            else:
                res_quant = quantized_adapter.predict_detection(img_path)
            quant_times.append((time.perf_counter() - t1) * 1000.0)

            # 3. 对比空间/置信度的一致性作为精度跌落估算
            if original_adapter.model_type == "classification":
                # 分类判断标签是否一致
                sim = 1.0 if res_orig.get("label") == res_quant.get("label") else 0.0
                similarity_scores.append(sim)
            else:
                # 目标检测对比检测框的平均 IoU
                from src.processor.consensus_service import ConsensusEvaluator
                evaluator = ConsensusEvaluator(self.config)
                report = evaluator.evaluate_consensus(res_orig, res_quant)
                similarity_scores.append(report.get("consensus_score", 1.0))

        avg_orig_ms = float(np.mean(orig_times)) if orig_times else 1.0
        avg_quant_ms = float(np.mean(quant_times)) if quant_times else 1.0
        avg_similarity = float(np.mean(similarity_scores)) if similarity_scores else 1.0

        speedup = round((1.0 - avg_quant_ms / avg_orig_ms) * 100.0, 2) if avg_orig_ms > 0 else 0.0
        decay = round((1.0 - avg_similarity) * 100.0, 2)

        return {
            "avg_speedup_pct": speedup,
            "precision_decay_pct": max(0.0, decay),
            "original_avg_ms": round(avg_orig_ms, 2),
            "quantized_avg_ms": round(avg_quant_ms, 2)
        }
