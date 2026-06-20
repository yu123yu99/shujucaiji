import os
import cv2
import numpy as np
import logging
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

try:
    import onnxruntime as ort
except ImportError:
    ort = None

class SAMModelAdapter:
    """
    Segment Anything (SAM) 本地 ONNX 推理适配器。
    用于处理交互式点击和选框的多模态分割推理。
    所有参数均从全局配置中读取，杜绝硬编码。
    """
    def __init__(self, config_manager):
        self.config = config_manager
        
        if ort is None:
            raise ImportError("onnxruntime is not installed. Please install onnxruntime to run SAM locally.")

        # 从配置管理器中读取参数
        self.encoder_path = self.config.get("models.local.sam.encoder_model_path", "data/models/sam_encoder.onnx")
        self.decoder_path = self.config.get("models.local.sam.decoder_model_path", "data/models/sam_decoder.onnx")
        self.conf_threshold = float(self.config.get("models.local.sam.conf_threshold", 0.0))
        self.img_size = int(self.config.get("models.local.sam.img_size", 1024))
        
        # 归一化均值标准差
        self.mean = np.array(self.config.get("models.local.sam.mean", [123.675, 116.28, 103.53]), dtype=np.float32)
        self.std = np.array(self.config.get("models.local.sam.std", [58.395, 57.12, 57.375]), dtype=np.float32)
        
        providers = self.config.get("models.local.sam.providers", ["CPUExecutionProvider"])

        if not os.path.exists(self.encoder_path):
            raise FileNotFoundError(f"SAM Encoder model file not found at: {self.encoder_path}")
        if not os.path.exists(self.decoder_path):
            raise FileNotFoundError(f"SAM Decoder model file not found at: {self.decoder_path}")

        # 加载 ONNX 推理会话
        try:
            self.encoder_sess = ort.InferenceSession(self.encoder_path, providers=providers)
            self.decoder_sess = ort.InferenceSession(self.decoder_path, providers=providers)
            logger.info("SAM Encoder & Decoder loaded successfully.")
        except Exception as e:
            logger.warning(f"Failed to load SAM models with providers {providers}: {e}. Fallback to CPU.")
            self.encoder_sess = ort.InferenceSession(self.encoder_path, providers=["CPUExecutionProvider"])
            self.decoder_sess = ort.InferenceSession(self.decoder_path, providers=["CPUExecutionProvider"])

        # 解析输入输出节点名称，增强适应不同版本导出的 ONNX
        self.encoder_input_name = self.encoder_sess.get_inputs()[0].name
        self.encoder_output_name = self.encoder_sess.get_outputs()[0].name

        # 缓存 Decoder 输入输出映射
        self.decoder_inputs = {}
        for inp in self.decoder_sess.get_inputs():
            name = inp.name
            if "embed" in name.lower():
                self.decoder_inputs["image_embeddings"] = name
            elif "coords" in name.lower() or "point_coords" in name.lower():
                self.decoder_inputs["point_coords"] = name
            elif "labels" in name.lower() or "point_labels" in name.lower():
                self.decoder_inputs["point_labels"] = name
            elif "mask_input" in name.lower():
                self.decoder_inputs["mask_input"] = name
            elif "has_mask" in name.lower():
                self.decoder_inputs["has_mask_input"] = name
            elif "orig_im" in name.lower() or "orig_size" in name.lower():
                self.decoder_inputs["orig_im_size"] = name
                
        self.decoder_output_name = self.decoder_sess.get_outputs()[0].name

    def _preprocess(self, img: np.ndarray) -> tuple:
        """
        SAM 图像前处理：长边比例等比缩放 + 右/下 Padding 至 1024x1024 + 均值归一化。
        """
        orig_h, orig_w = img.shape[:2]
        
        # 1. 计算缩放比，将长边调整到指定大小
        scale = float(self.img_size) / max(orig_h, orig_w)
        new_h, new_w = int(orig_h * scale), int(orig_w * scale)
        
        resized = cv2.resize(img, (new_w, new_h))
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        
        # 2. 减均值除以标准差归一化
        normalized = (rgb.astype(np.float32) - self.mean) / self.std
        
        # 3. 对右边和下边进行零填充以凑齐 1024x1024
        pad_h = self.img_size - new_h
        pad_w = self.img_size - new_w
        padded = np.pad(normalized, ((0, pad_h), (0, pad_w), (0, 0)), mode='constant', constant_values=0)
        
        # 4. 转为 NCHW 格式张量
        input_tensor = padded.transpose(2, 0, 1)[None, :, :, :]
        return input_tensor, scale, orig_h, orig_w

    def predict_segmentation(self, img: np.ndarray, bbox: Optional[List[float]] = None, clicks: Optional[List[Dict[str, Any]]] = None) -> List[List[List[float]]]:
        """
        使用 SAM 进行交互式分割，返回多边形顶点的归一化二维点坐标集。
        """
        if img is None:
            raise ValueError("Input image is None")
            
        # 1. 前处理
        input_tensor, scale, orig_h, orig_w = self._preprocess(img)
        
        # 2. 计算 Image Embeddings
        encoder_outputs = self.encoder_sess.run([self.encoder_output_name], {self.encoder_input_name: input_tensor})
        image_embeddings = encoder_outputs[0]
        
        # 3. 组织 Clicks 和 BBox 的提示点
        prompt_coords = []
        prompt_labels = []
        
        # A. 如果有边界框输入
        if bbox and len(bbox) == 4:
            ymin, xmin, ymax, xmax = bbox
            # 将归一化坐标转换为原始尺寸的像素坐标，并乘以缩放比例以映射到缩放后的坐标尺度上
            x1 = xmin * orig_w * scale
            y1 = ymin * orig_h * scale
            x2 = xmax * orig_w * scale
            y2 = ymax * orig_h * scale
            # 边界框通常添加为两个点（左上角 label=2，右下角 label=3）
            prompt_coords.extend([[x1, y1], [x2, y2]])
            prompt_labels.extend([2, 3])
            
        # B. 如果有点点击交互输入
        if clicks:
            for click in clicks:
                cx = click["x"] * orig_w * scale
                cy = click["y"] * orig_h * scale
                is_fg = click.get("is_foreground", True)
                prompt_coords.append([cx, cy])
                prompt_labels.append(1 if is_fg else 0)
                
        # C. 确保至少有一个点输入，如果均为空，默认塞入中心点为前景点
        if not prompt_coords:
            prompt_coords.append([orig_w * 0.5 * scale, orig_h * 0.5 * scale])
            prompt_labels.append(1)
            
        coords_arr = np.array([prompt_coords], dtype=np.float32)
        labels_arr = np.array([prompt_labels], dtype=np.float32)
        
        # 4. 准备 Decoder 的所有输入参数并执行推理
        decoder_feed = {
            self.decoder_inputs["image_embeddings"]: image_embeddings,
            self.decoder_inputs["point_coords"]: coords_arr,
            self.decoder_inputs["point_labels"]: labels_arr,
            self.decoder_inputs["mask_input"]: np.zeros((1, 1, 256, 256), dtype=np.float32),
            self.decoder_inputs["has_mask_input"]: np.array([0.0], dtype=np.float32),
            self.decoder_inputs["orig_im_size"]: np.array([orig_h, orig_w], dtype=np.float32)
        }
        
        decoder_outputs = self.decoder_sess.run([self.decoder_output_name], decoder_feed)
        masks = decoder_outputs[0]  # Shape: [1, num_masks, H, W]
        
        # 5. 提取最高得分或第一个掩码并计算边界轮廓
        # 取第一个 mask 的第 0 个通道 (SAM 通常输出多个不同细致度的 mask，0号为主要 mask)
        mask = masks[0, 0, :, :]
        
        # 因为输出 logits 可能是未激活的，通常以 0.0 为划分边界，或者如果是概率则以 0.5 划分
        bin_mask = np.where(mask > self.conf_threshold, 255, 0).astype(np.uint8)
        
        # 6. 计算轮廓并转换为归一化的多边形顶点集
        contours, _ = cv2.findContours(bin_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        polygons = []
        epsilon_ratio = self.config.get("processors.polygon_segmentation.default_epsilon_ratio", 0.02)
        min_area = self.config.get("processors.polygon_segmentation.default_min_area", 100.0)
        
        for contour in contours:
            if cv2.contourArea(contour) < min_area:
                continue
                
            epsilon = epsilon_ratio * cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, epsilon, True)
            
            pts = []
            for pt in approx:
                px, py = pt[0]
                # 归一化输出
                pts.append([float(px / orig_w), float(py / orig_h)])
                
            if len(pts) >= 3:
                polygons.append(pts)
                
        return polygons
