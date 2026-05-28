import cv2
import numpy as np
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class HistogramEqualizationProcessor(BaseImageProcessor):
    """
    直方图均衡化处理器。
    支持对灰度图进行标准均衡化。
    针对彩色图像，自动转换到 YCrCb 色彩空间并只对 Y (亮度) 通道进行均衡化，避免产生色偏。
    """
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        # 1. 如果是单通道灰度图，直接均衡化
        if len(image.shape) == 2 or (len(image.shape) == 3 and image.shape[2] == 1):
            return cv2.equalizeHist(image)
            
        # 2. 如果是 3 通道 BGR 彩色图
        elif len(image.shape) == 3 and image.shape[2] == 3:
            # 转到 YCrCb 色彩空间
            ycrcb = cv2.cvtColor(image, cv2.COLOR_BGR2YCrCb)
            # 分离通道
            channels = list(cv2.split(ycrcb))
            # 对 Y 通道 (亮度通道) 进行直方图均衡化
            channels[0] = cv2.equalizeHist(channels[0])
            # 合并通道
            cv2.merge(channels, ycrcb)
            # 转回 BGR 彩色空间
            return cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2BGR)
            
        # 3. 如果是 4 通道 BGRA 彩色图
        elif len(image.shape) == 3 and image.shape[2] == 4:
            bgr = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
            ycrcb = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
            channels = list(cv2.split(ycrcb))
            channels[0] = cv2.equalizeHist(channels[0])
            cv2.merge(channels, ycrcb)
            bgr_eq = cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2BGR)
            # 将 alpha 通道放回去
            bgra_eq = cv2.merge([bgr_eq[:,:,0], bgr_eq[:,:,1], bgr_eq[:,:,2], image[:,:,3]])
            return bgra_eq
            
        return image
