import cv2
import numpy as np
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class CannyEdgeProcessor(BaseImageProcessor):
    """
    Canny 边缘检测处理器。
    输入图像可以为彩色或灰度，输出单通道边缘强度图像。
    """
    def __init__(self, config_manager: ConfigManager, threshold1: float = None, threshold2: float = None):
        self.config = config_manager
        self.threshold1 = threshold1 if threshold1 is not None else self.config.get("processors.canny_edge.default_threshold1", 100)
        self.threshold2 = threshold2 if threshold2 is not None else self.config.get("processors.canny_edge.default_threshold2", 200)

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        # 1. 检查图像通道数，如果是彩色则转换为灰度，增强边缘提取效果
        if len(image.shape) == 3 and image.shape[2] == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        elif len(image.shape) == 3 and image.shape[2] == 4:
            gray = cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
        else:
            gray = image.copy()
            
        # 2. 执行 Canny 边缘检测
        edges = cv2.Canny(gray, self.threshold1, self.threshold2)
        return edges
