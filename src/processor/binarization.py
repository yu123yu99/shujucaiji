import cv2
import numpy as np
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class BinarizationProcessor(BaseImageProcessor):
    """
    图像二值化处理器。
    支持标准二值化 (THRESH_BINARY) 以及大津算法自动阈值 (THRESH_OTSU)。
    """
    def __init__(self, config_manager: ConfigManager, threshold: int = None, max_value: int = None, binarization_type: str = None):
        self.config = config_manager
        
        # 参数绑定：若未传入，从配置文件读取
        self.threshold = threshold if threshold is not None else self.config.get("processors.binarization.default_threshold", 127)
        self.max_value = max_value if max_value is not None else self.config.get("processors.binarization.max_value", 255)
        self.binarization_type_str = binarization_type or self.config.get("processors.binarization.type", "THRESH_BINARY")

        # 映射 OpenCV 标识符
        self._type_map = {
            "THRESH_BINARY": cv2.THRESH_BINARY,
            "THRESH_BINARY_INV": cv2.THRESH_BINARY_INV,
            "THRESH_OTSU": cv2.THRESH_OTSU
        }
        
        self.cv_type = self._type_map.get(self.binarization_type_str, cv2.THRESH_BINARY)
        # 如果是大津法，通常会自动计算阈值，但我们可以把标识符组合起来 (例如: cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        if "OTSU" in self.binarization_type_str:
            self.cv_type = cv2.THRESH_BINARY | cv2.THRESH_OTSU

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        # 1. 检查图像通道数，若是彩色图像，转为灰度图
        if len(image.shape) == 3 and image.shape[2] == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        elif len(image.shape) == 3 and image.shape[2] == 4:
            gray = cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
        else:
            gray = image.copy()
            
        # 2. 执行二值化
        _, binary_img = cv2.threshold(gray, self.threshold, self.max_value, self.cv_type)
        return binary_img
