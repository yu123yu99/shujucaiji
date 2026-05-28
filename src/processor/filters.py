import cv2
import numpy as np
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class MeanFilterProcessor(BaseImageProcessor):
    """
    均值滤波处理器。
    """
    def __init__(self, config_manager: ConfigManager, kernel_size: int = None):
        self.config = config_manager
        # 若未提供参数，则从配置中读取
        self.kernel_size = kernel_size or self.config.get("processors.mean_filter.default_kernel_size", 3)
        
        # 确保卷积核为奇数且大于0
        if self.kernel_size % 2 == 0 or self.kernel_size <= 0:
            raise ValueError(f"Kernel size must be a positive odd integer, got {self.kernel_size}")

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
        return cv2.blur(image, (self.kernel_size, self.kernel_size))


class MedianFilterProcessor(BaseImageProcessor):
    """
    中值滤波处理器（对应真值滤波/平滑处理中的重要非线性滤波器）。
    """
    def __init__(self, config_manager: ConfigManager, kernel_size: int = None):
        self.config = config_manager
        self.kernel_size = kernel_size or self.config.get("processors.median_filter.default_kernel_size", 3)
        
        if self.kernel_size % 2 == 0 or self.kernel_size <= 0:
            raise ValueError(f"Kernel size must be a positive odd integer, got {self.kernel_size}")

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
        return cv2.medianBlur(image, self.kernel_size)


class GaussianBlurProcessor(BaseImageProcessor):
    """
    高斯滤波处理器。
    """
    def __init__(self, config_manager: ConfigManager, kernel_size: int = None, sigma: float = None):
        self.config = config_manager
        self.kernel_size = kernel_size or self.config.get("processors.gaussian_blur.default_kernel_size", 5)
        self.sigma = sigma if sigma is not None else self.config.get("processors.gaussian_blur.default_sigma", 1.0)
        
        if self.kernel_size % 2 == 0 or self.kernel_size <= 0:
            raise ValueError(f"Kernel size must be a positive odd integer, got {self.kernel_size}")

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
        return cv2.GaussianBlur(image, (self.kernel_size, self.kernel_size), self.sigma)


class ResizeProcessor(BaseImageProcessor):
    """
    尺寸缩放处理器。
    支持将图片缩放到指定的宽度和高度。
    """
    def __init__(self, config_manager: ConfigManager, width: int = None, height: int = None):
        self.config = config_manager
        self.width = width or self.config.get("processors.resize.default_width", 640)
        self.height = height or self.config.get("processors.resize.default_height", 480)

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
        return cv2.resize(image, (self.width, self.height))
