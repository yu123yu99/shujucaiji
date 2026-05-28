import os
import cv2
import numpy as np
from typing import List, Dict, Any
from src.config.config_manager import ConfigManager
from src.inference.base_adapter import BaseModelAdapter

try:
    import onnxruntime as ort
except ImportError:
    ort = None

class ONNXModelAdapter(BaseModelAdapter):
    """
    ONNX 模型推理适配器。
    用于加载用户上传的 .onnx 模型文件并进行推理。
    本类以通用的 YOLO (目标检测) 和 ResNet/MobileNet (图像分类) 为框架进行前/后处理。
    """
    # 类级别共享的推理 Session 缓存，避免高频点击预测时重复读盘与初始化 InferenceSession
    _session_cache = {}
    
    def __init__(self, config_manager: ConfigManager, model_path: str, model_type: str = "detection"):
        """
        Args:
            config_manager (ConfigManager): 全局配置管理器。
            model_path (str): ONNX 模型文件的本地路径。
            model_type (str): 模型类型，'detection' 或 'classification'。
        """
        self.config = config_manager
        self.model_path = model_path
        self.model_type = model_type
        
        if ort is None:
            raise ImportError("onnxruntime is not installed. Please run pip install onnxruntime.")
            
        if not os.path.exists(self.model_path):
            raise FileNotFoundError(f"ONNX model file not found at: {self.model_path}")
            
        # 读取配置中的推理运行器 (如 CPU / CUDA)
        providers = self.config.get("models.local.onnx.providers", ["CPUExecutionProvider"])
        
        cache_key = (self.model_path, tuple(providers))
        if cache_key in ONNXModelAdapter._session_cache:
            # 命中缓存，复制缓存的 session 属性
            cached_data = ONNXModelAdapter._session_cache[cache_key]
            self.session = cached_data["session"]
            self.input_name = cached_data["input_name"]
            self.input_shape = cached_data["input_shape"]
            self.output_names = cached_data["output_names"]
            self.img_height = cached_data["img_height"]
            self.img_width = cached_data["img_width"]
        else:
            # 未命中缓存，重新读盘加载并存入
            self.session = ort.InferenceSession(self.model_path, providers=providers)
            
            # 获取输入输出节点信息
            self.input_name = self.session.get_inputs()[0].name
            self.input_shape = self.session.get_inputs()[0].shape  # 通常为 [batch, channel, height, width]
            self.output_names = [output.name for output in self.session.get_outputs()]
            
            # 默认输入尺寸设定 (一般为 224x224 或 640x640)
            self.img_height = self.input_shape[2] if isinstance(self.input_shape[2], int) else (640 if model_type == "detection" else 224)
            self.img_width = self.input_shape[3] if isinstance(self.input_shape[3], int) else (640 if model_type == "detection" else 224)
            
            ONNXModelAdapter._session_cache[cache_key] = {
                "session": self.session,
                "input_name": self.input_name,
                "input_shape": self.input_shape,
                "output_names": self.output_names,
                "img_height": self.img_height,
                "img_width": self.img_width
            }
        
        # 动态加载外部类名映射，杜绝脚本内部参数硬编码
        self.class_names = self.config.get("models.local.onnx.class_names", [])

    def _preprocess(self, image_path_or_array) -> tuple:
        """
        通用的图像前处理：支持路径或图像 ndarray 数组。
        """
        if isinstance(image_path_or_array, np.ndarray):
            original_img = image_path_or_array
        else:
            original_img = cv2.imread(image_path_or_array)
            
        if original_img is None:
            raise ValueError(f"Could not read image from: {image_path_or_array}")
            
        orig_h, orig_w = original_img.shape[:2]
        
        # 调整尺寸到模型需要的输入尺寸
        resized = cv2.resize(original_img, (self.img_width, self.img_height))
        # 转换为 RGB 格式
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        # 归一化到 0.0 ~ 1.0
        normalized = rgb.astype(np.float32) / 255.0
        
        # 调整轴为 NCHW (batch_size, channels, height, width)
        chw = np.transpose(normalized, (2, 0, 1))
        nchw = np.expand_dims(chw, axis=0)
        
        return nchw, original_img, orig_h, orig_w

    def predict_classification(self, image_path_or_array) -> Dict[str, Any]:
        """
        通用图像分类推理 (支持路径或图像 ndarray 数组)
        """
        if self.model_type != "classification":
            raise ValueError(f"Model is initialized as {self.model_type}, but predict_classification was called.")
            
        input_data, _, _, _ = self._preprocess(image_path_or_array)
        
        # 执行推理
        outputs = self.session.run(self.output_names, {self.input_name: input_data})
        output_tensor = outputs[0]  # 通常第一个输出是 logits [1, num_classes]
        
        # Softmax 算概率
        logits = output_tensor[0]
        exp_logits = np.exp(logits - np.max(logits))  # 防溢出
        probs = exp_logits / np.sum(exp_logits)
        
        best_class_idx = int(np.argmax(probs))
        confidence = float(probs[best_class_idx])
        
        return {
            "label": f"class_{best_class_idx}",
            "confidence": confidence
        }

    def predict_detection(self, image_path_or_array) -> List[Dict[str, Any]]:
        """
        通用目标检测推理 (支持路径或图像 ndarray 数组)
        """
        if self.model_type != "detection":
            raise ValueError(f"Model is initialized as {self.model_type}, but predict_detection was called.")
            
        input_data, _, orig_h, orig_w = self._preprocess(image_path_or_array)
        
        # 执行推理
        outputs = self.session.run(self.output_names, {self.input_name: input_data})
        output_tensor = outputs[0]  # shape: [1, 84, 8400] 或 [1, 8400, 84]
        
        # 适配不同尺寸的 YOLO 输出，做转置使其 shape 统一为 [8400, 84]
        if output_tensor.shape[1] < output_tensor.shape[2]:
            output_tensor = np.transpose(output_tensor[0], (1, 0))
        else:
            output_tensor = output_tensor[0]
            
        # 边界框解析与非极大值抑制 (NMS)
        conf_threshold = self.config.get("models.local.onnx.conf_threshold", 0.25)
        nms_threshold = self.config.get("models.local.onnx.nms_threshold", 0.45)
        
        boxes = []
        confidences = []
        class_ids = []
        
        # YOLOv8 输出格式: 前 4 列为 x_center, y_center, width, height (相对于输入尺寸 640x640)
        # 后续为各类别的置信度分数
        num_classes = output_tensor.shape[1] - 4
        
        for row in output_tensor:
            scores = row[4:]
            class_id = np.argmax(scores)
            confidence = scores[class_id]
            
            if confidence > conf_threshold:
                # 获取中点坐标和宽高
                xc, yc, w, h = row[0:4]
                
                # 转换到左上角坐标 (相对于输入尺寸)
                x = xc - w / 2
                y = yc - h / 2
                
                # 缩放到原始图像尺寸
                x_scale = orig_w / self.img_width
                y_scale = orig_h / self.img_height
                
                boxes.append([int(x * x_scale), int(y * y_scale), int(w * x_scale), int(h * y_scale)])
                confidences.append(float(confidence))
                class_ids.append(int(class_id))
                
        # 执行 OpenCV NMS 去重
        indices = cv2.dnn.NMSBoxes(boxes, confidences, conf_threshold, nms_threshold)
        
        # 优先从全局配置中加载动态类名列表，降级退避至默认 COCO 80 类，彻底避免脚本内硬编码
        classes = self.class_names if self.class_names else [
            "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
            "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
            "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
            "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
            "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
            "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
            "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone",
            "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
            "hair drier", "toothbrush"
        ]

        detections = []
        if len(indices) > 0:
            # 兼容 opencv 旧版本中返回一维或二维数组的情况
            flat_indices = indices.flatten()
            for idx in flat_indices:
                x, y, w, h = boxes[idx]
                
                # 计算归一化坐标 [ymin, xmin, ymax, xmax]，范围在 0.0 ~ 1.0 之间
                ymin = max(0.0, y / orig_h)
                xmin = max(0.0, x / orig_w)
                ymax = min(1.0, (y + h) / orig_h)
                xmax = min(1.0, (x + w) / orig_w)
                
                class_id = class_ids[idx]
                label_name = classes[class_id] if class_id < len(classes) else f"class_{class_id}"
                
                detections.append({
                    "label": label_name,
                    "confidence": confidences[idx],
                    "box": [ymin, xmin, ymax, xmax]
                })
                
        return detections
