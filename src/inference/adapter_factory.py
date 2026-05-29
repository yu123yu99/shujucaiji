#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
SOLID Model Adapter Registry & Factory
- Adheres to Open-Closed Principle (OCP)
- Provides registration and retrieval for API, ONNX, and PyTorch adapters
- Extremely extensible, allowing new adapter registration without modifying route files
"""
import logging
from typing import Dict, Callable, Any
from src.config.config_manager import ConfigManager

logger = logging.getLogger(__name__)

class ModelAdapterFactory:
    """
    Model Adapter Registry Factory (Registry & Strategy Pattern)
    """
    _registry: Dict[str, Callable[[ConfigManager, Any], Any]] = {}

    @classmethod
    def register(cls, name: str):
        """
        Decorator to register a new model adapter creator function.
        """
        def decorator(creator_fn: Callable[[ConfigManager, Any], Any]):
            cls._registry[name] = creator_fn
            logger.info(f"Successfully registered model adapter: '{name}' in ModelAdapterFactory.")
            return creator_fn
        return decorator

    @classmethod
    def get_adapter(cls, name: str, config: ConfigManager, req: Any) -> Any:
        """
        Retrieve and build a registered adapter by its source name.
        """
        if name not in cls._registry:
            raise ValueError(f"Unknown model adapter source '{name}'. Currently registered: {list(cls._registry.keys())}")
        
        creator = cls._registry[name]
        return creator(config, req)

# --- Core Adapters Self-Registration ---

@ModelAdapterFactory.register("api")
def create_api_adapter(config: ConfigManager, req: Any) -> Any:
    from src.inference.api_adapter import APIModelAdapter
    provider = getattr(req, "api_provider", "openai")
    return APIModelAdapter(config, provider=provider)

@ModelAdapterFactory.register("onnx")
def create_onnx_adapter(config: ConfigManager, req: Any) -> Any:
    from src.inference.onnx_adapter import ONNXModelAdapter
    model_path = getattr(req, "model_path", None)
    task_type = getattr(req, "task_type", "detection")
    if not model_path:
        raise ValueError("model_path is required for ONNX inference.")
    return ONNXModelAdapter(config, model_path, model_type=task_type)

@ModelAdapterFactory.register("pytorch")
def create_pytorch_adapter(config: ConfigManager, req: Any) -> Any:
    from src.inference.pytorch_adapter import PyTorchModelAdapter
    model_path = getattr(req, "model_path", None)
    backbone = getattr(req, "backbone", None)
    task_type = getattr(req, "task_type", "classification")
    if not model_path:
        raise ValueError("model_path is required for PyTorch inference.")
    return PyTorchModelAdapter(
        config,
        model_path=model_path,
        backbone=backbone,
        model_type=task_type
    )
