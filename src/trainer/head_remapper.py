#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
SOLID Model Head Remapper Strategies
- Under Option B: Implement Model Head Remapper Strategy (OCP & SRP compliance)
- Decouples Backbone classification remapping from FineTuner
- Utilizes factory registry to allow seamless expansion for new backbones (like ViT)
"""
import logging
from abc import ABC, abstractmethod
from typing import Dict, Type, Any

logger = logging.getLogger(__name__)

class BaseHeadRemapper(ABC):
    """
    Abstract Base Class for Model Head Remapping (Strategy Pattern)
    """
    @abstractmethod
    def remap(self, model: Any, num_classes: int) -> Any:
        """
        Modify the output layer classification channels to match the target num_classes
        """
        pass


class ResNetHeadRemapper(BaseHeadRemapper):
    """
    Remapper Strategy for ResNet based classification backbones
    """
    def remap(self, model: Any, num_classes: int) -> Any:
        import torch.nn as nn
        if hasattr(model, 'fc'):
            in_features = model.fc.in_features
            model.fc = nn.Linear(in_features, num_classes)
            logger.info(f"Successfully remapped ResNet classification head 'fc' to {num_classes} classes.")
            return model
        raise ValueError("Model does not possess standard ResNet 'fc' attribute.")


class MobileNetHeadRemapper(BaseHeadRemapper):
    """
    Remapper Strategy for MobileNet / EfficientNet based classification backbones
    """
    def remap(self, model: Any, num_classes: int) -> Any:
        import torch.nn as nn
        if hasattr(model, 'classifier'):
            classifier = model.classifier
            if isinstance(classifier, nn.Sequential):
                for i, layer in reversed(list(enumerate(classifier))):
                    if isinstance(layer, nn.Linear):
                        in_features = layer.in_features
                        classifier[i] = nn.Linear(in_features, num_classes)
                        logger.info(f"Successfully remapped Sequential classifier layer {i} to {num_classes} classes.")
                        return model
            elif isinstance(classifier, nn.Linear):
                in_features = classifier.in_features
                model.classifier = nn.Linear(in_features, num_classes)
                logger.info(f"Successfully remapped Linear classifier to {num_classes} classes.")
                return model
        raise ValueError("Model does not possess standard MobileNet 'classifier' attribute.")


class ViTHeadRemapper(BaseHeadRemapper):
    """
    Remapper Strategy for Vision Transformer (ViT) based backbones (Extensible Design)
    """
    def remap(self, model: Any, num_classes: int) -> Any:
        import torch.nn as nn
        if hasattr(model, 'heads'): # Standard ViT head
            if hasattr(model.heads, 'head') and isinstance(model.heads.head, nn.Linear):
                in_features = model.heads.head.in_features
                model.heads.head = nn.Linear(in_features, num_classes)
                logger.info(f"Successfully remapped ViT heads.head classification layer to {num_classes} classes.")
                return model
        raise ValueError("Model does not possess standard ViT 'heads.head' attribute.")


class HeadRemapperFactory:
    """
    Factory Registry for Head Remapper strategies
    """
    _registry: Dict[str, Type[BaseHeadRemapper]] = {}

    @classmethod
    def register(cls, backbone_type: str, remapper_cls: Type[BaseHeadRemapper]):
        cls._registry[backbone_type.lower()] = remapper_cls
        logger.info(f"Registered head remapper strategy '{backbone_type}' in HeadRemapperFactory.")

    @classmethod
    def get_remapper(cls, model: Any) -> BaseHeadRemapper:
        """
        Dynamically probe the model architecture and match it to a registered strategy,
        preventing manual if-else branching in controller.
        """
        # Dynamic probing based on attributes
        if hasattr(model, 'fc'):
            return cls._registry.get("resnet")()
        elif hasattr(model, 'classifier'):
            return cls._registry.get("mobilenet")()
        elif hasattr(model, 'heads'):
            return cls._registry.get("vit")()
        
        # Fallback to default or raise exception
        raise NotImplementedError(
            "This model architecture backbone classifier modification is not supported. "
            "Please register a custom BaseHeadRemapper in HeadRemapperFactory."
        )

# --- Core Remapper Self-Registration ---
HeadRemapperFactory.register("resnet", ResNetHeadRemapper)
HeadRemapperFactory.register("mobilenet", MobileNetHeadRemapper)
HeadRemapperFactory.register("vit", ViTHeadRemapper)
