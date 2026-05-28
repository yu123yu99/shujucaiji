import os
import cv2
import numpy as np
from typing import List, Dict, Any
from src.config.config_manager import ConfigManager
from src.inference.base_adapter import BaseModelAdapter

try:
    import torch
    import torchvision.models as tv_models
    import torchvision.transforms as transforms
except ImportError:
    torch = None
    tv_models = None
    transforms = None

class PyTorchModelAdapter(BaseModelAdapter):
    """
    PyTorch 模型推理适配器。
    从本地加载 .pth 权重文件，并映射到 torchvision 预设网络模型或自定义模型中进行推理。
    所有使用的硬件设备 (CPU/CUDA) 均通过 ConfigManager 动态配置。
    """
    # 类级别共享的模型加载缓存，避免高频点击推理时重复读盘与重载权重
    _model_cache = {}
    
    def __init__(self, config_manager: ConfigManager, model_path: str, backbone: str = None, model_type: str = "classification"):
        self.config = config_manager
        self.model_path = model_path
        self.model_type = model_type
        
        if torch is None:
            raise ImportError("PyTorch/Torchvision is not installed. Please run pip install torch torchvision.")
            
        if not os.path.exists(self.model_path):
            raise FileNotFoundError(f"PyTorch weights file not found at: {self.model_path}")

        # 1. 确定运行硬件设备
        device_config = self.config.get("models.local.pytorch.device", "cpu")
        self.device = torch.device("cuda" if device_config == "cuda" and torch.cuda.is_available() else "cpu")
        
        # 2. 确定模型骨架类型 (例如 resnet50)
        self.backbone = backbone or self.config.get("models.local.pytorch.default_backbone", "resnet50")
        
        cache_key = (self.model_path, self.backbone, str(self.device), self.model_type)
        if cache_key in PyTorchModelAdapter._model_cache:
            # 命中缓存
            self.model = PyTorchModelAdapter._model_cache[cache_key]
        else:
            # 未命中缓存，进行实例化加载并归入缓存
            self.model = self._build_model_structure()
            self._load_weights()
            self.model.to(self.device)
            self.model.eval()
            PyTorchModelAdapter._model_cache[cache_key] = self.model

        # 4. 初始化图像预处理，参数从 config 动态读取，消除硬编码
        img_size = int(self.config.get("training.classification_img_size", 224))
        norm_mean = self.config.get("training.normalization_mean", [0.485, 0.456, 0.406])
        norm_std = self.config.get("training.normalization_std", [0.229, 0.224, 0.225])
        
        self.transform = transforms.Compose([
            transforms.ToPILImage(),
            transforms.Resize((img_size, img_size)),
            transforms.ToTensor(),
            transforms.Normalize(mean=norm_mean, std=norm_std)
        ])

    def _build_model_structure(self) -> Any:
        """
        根据指定的骨架(Backbone)实例化空结构，为加载权重做准备。
        """
        # 可支持更多 torchvision 网络骨架
        supported_backbones = {
            "resnet50": tv_models.resnet50,
            "resnet18": tv_models.resnet18,
            "mobilenet_v3": tv_models.mobilenet_v3_large,
            "efficientnet_b0": tv_models.efficientnet_b0
        }
        
        if self.backbone not in supported_backbones:
            raise ValueError(f"Unsupported backbone: {self.backbone}. Supported: {list(supported_backbones.keys())}")
            
        # 实例化结构（不带 pretrained 权重）
        model_fn = supported_backbones[self.backbone]
        return model_fn(pretrained=False)

    def _adjust_output_layer(self, num_classes: int) -> None:
        """
        根据权重中读取的实际类别数，动态修改模型最后一层的通道数，避免 PyTorch 加载时的 size mismatch 报错。
        """
        import torch.nn as nn
        if hasattr(self.model, 'fc'):  # ResNet
            in_features = self.model.fc.in_features
            self.model.fc = nn.Linear(in_features, num_classes)
        elif hasattr(self.model, 'classifier'):  # MobileNet / EfficientNet
            if isinstance(self.model.classifier, nn.Sequential):
                for i, layer in reversed(list(enumerate(self.model.classifier))):
                    if isinstance(layer, nn.Linear):
                        in_features = layer.in_features
                        self.model.classifier[i] = nn.Linear(in_features, num_classes)
                        break
            elif isinstance(self.model.classifier, nn.Linear):
                in_features = self.model.classifier.in_features
                self.model.classifier = nn.Linear(in_features, num_classes)

    def _load_weights(self) -> None:
        """
        加载权重。支持加载完整的 state_dict 或者是包含结构信息的整个 model，并能够自动对齐输出维度。
        """
        try:
            # 引入 PyTorch 反序列化安全过滤选项，防止 pickle 反序列化漏洞攻击
            weights_only_config = self.config.get("models.local.pytorch.weights_only", True)
            
            import inspect
            sig = inspect.signature(torch.load)
            if 'weights_only' in sig.parameters:
                checkpoint = torch.load(self.model_path, map_location=self.device, weights_only=weights_only_config)
            else:
                checkpoint = torch.load(self.model_path, map_location=self.device)
            state_dict = checkpoint.get('state_dict', checkpoint) if isinstance(checkpoint, dict) else None
            
            # 检测权重中真实的类别通道数并自适应调整空网络结构
            if state_dict is not None:
                num_classes = None
                if 'fc.weight' in state_dict:
                    num_classes = state_dict['fc.weight'].shape[0]
                elif 'classifier.weight' in state_dict:
                    num_classes = state_dict['classifier.weight'].shape[0]
                else:
                    # 遍历寻找最后一层 linear 层的 weight
                    for key in reversed(list(state_dict.keys())):
                        if key.endswith('.weight') and len(state_dict[key].shape) == 2:
                            num_classes = state_dict[key].shape[0]
                            break
                
                if num_classes is not None:
                    self._adjust_output_layer(num_classes)
            
            # 安全载入权重
            if isinstance(checkpoint, dict):
                if 'state_dict' in checkpoint:
                    self.model.load_state_dict(checkpoint['state_dict'])
                else:
                    self.model.load_state_dict(checkpoint)
            else:
                self.model = checkpoint
        except Exception as e:
            raise RuntimeError(f"Failed to load PyTorch weights from {self.model_path}: {e}")

    def predict_classification(self, image_path: str) -> Dict[str, Any]:
        if self.model_type != "classification":
            raise ValueError("Model is not set to classification mode.")
            
        # 读取图片
        img = cv2.imread(image_path)
        if img is None:
            raise ValueError(f"Failed to read image from {image_path}")
            
        img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        
        # 预处理并转换为 Tensor 并送入设备
        input_tensor = self.transform(img_rgb).unsqueeze(0).to(self.device)
        
        # 推理
        with torch.no_grad():
            outputs = self.model(input_tensor)
            probabilities = torch.nn.functional.softmax(outputs[0], dim=0)
            
        best_class_idx = int(torch.argmax(probabilities).cpu().item())
        confidence = float(probabilities[best_class_idx].cpu().item())
        
        return {
            "label": f"class_{best_class_idx}",
            "confidence": confidence
        }

    def predict_detection(self, image_path: str) -> List[Dict[str, Any]]:
        """
        PyTorch 目标检测预留接口。
        实际由于 YOLO 系列通常自带 PyTorch 加载方式（如 Ultralytics YOLO），
        本地 PyTorch 目标检测在真实环境中更推荐采用集成 ultralytics 库。
        此处作为符合接口规范的备用，如果需要支持 torchvision 的 Faster R-CNN，可以做类似的前后处理。
        """
        if self.model_type != "detection":
            raise ValueError("Model is not set to detection mode.")
            
        # 简易提示：在后续训练微调模块中我们会看到 YOLOv8 PyTorch 的集成
        print("For PyTorch Detection, please deploy ONNX format or use ultralytics wrapper.")
        return []
