import cv2
import numpy as np
from typing import Optional
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class TextOcrEnhanceProcessor(BaseImageProcessor):
    """
    OCR 文字区域与高对比度增强处理器。
    通过 LAB 空间的亮度通道 CLAHE 限制对比度自适应均衡化，
    辅以 Unsharp Masking 非锐化掩模高频提升笔画锐度，极大改善文字的可读性和 OCR 推理精度。
    """
    
    def __init__(self, 
                 config_manager: ConfigManager,
                 clip_limit: Optional[float] = None,
                 tile_grid_size: Optional[int] = None,
                 sharpen_strength: Optional[float] = None):
        """
        Args:
            config_manager (ConfigManager): 全局配置管理器。
            clip_limit (float): 对比度受限阈值，值越高对比度越强。
            tile_grid_size (int): 局部均衡化的网格大小。
            sharpen_strength (float): 边缘锐化强度因子。
        """
        self.config = config_manager
        
        # 参数从配置中动态获取，提供默认回退，绝无硬编码
        self.clip_limit = clip_limit if clip_limit is not None else float(self.config.get("processors.ocr_enhance.default_clip_limit", 3.0))
        self.grid_size = tile_grid_size if tile_grid_size is not None else int(self.config.get("processors.ocr_enhance.default_tile_grid_size", 8))
        self.sharpen_strength = sharpen_strength if sharpen_strength is not None else float(self.config.get("processors.ocr_enhance.default_sharpen_strength", 1.5))

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        h, w = image.shape[:2]
        
        # 1. 局部对比度均衡 (CLAHE)
        # 如果是彩色图像，将图像转换到 LAB 色彩空间，只对 L (亮度) 通道进行 CLAHE 以防偏色
        if len(image.shape) == 3:
            lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
            l, a, b = cv2.split(lab)
            
            clahe = cv2.createCLAHE(clipLimit=self.clip_limit, tileGridSize=(self.grid_size, self.grid_size))
            cl = clahe.apply(l)
            
            enhanced_img = cv2.merge((cl, a, b))
            enhanced_img = cv2.cvtColor(enhanced_img, cv2.COLOR_LAB2BGR)
        else:
            # 灰度图直接应用
            clahe = cv2.createCLAHE(clipLimit=self.clip_limit, tileGridSize=(self.grid_size, self.grid_size))
            enhanced_img = clahe.apply(image)
            
        # 2. 非锐化掩模 (Unsharp Masking) 边缘锐化增强文字笔画
        # 使用高斯平滑作为低通滤波器
        gaussian_sigma = float(self.config.get("processors.ocr_enhance.gaussian_sigma", 3.0))
        gaussian = cv2.GaussianBlur(enhanced_img, (0, 0), sigmaX=gaussian_sigma)
        
        # 细节算子 = 原图 - 模糊图
        # 锐化结果 = 原图 + 强度 * 细节
        sharpened = cv2.addWeighted(enhanced_img, 1.0 + self.sharpen_strength, gaussian, -self.sharpen_strength, 0)
        
        # 3. 截断到合理像素区间
        result = np.clip(sharpened, 0, 255).astype(np.uint8)
        
        return result
