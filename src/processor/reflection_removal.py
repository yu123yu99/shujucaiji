import cv2
import numpy as np
from typing import Optional
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class ReflectionRemovalProcessor(BaseImageProcessor):
    """
    自适应反光消除与修复处理器。
    通过动态亮度阈值捕获反光亮白块并构建反光掩膜，
    利用 Navier-Stokes (NS) 图像数字修复与修补技术还原反光表面被遮蔽的邻域纹理与本色。
    """
    
    def __init__(self, 
                 config_manager: ConfigManager,
                 threshold: Optional[int] = None,
                 inpaint_radius: Optional[int] = None):
        """
        Args:
            config_manager (ConfigManager): 全局配置管理器。
            threshold (int): 判定为反光高亮区的灰度/亮度阈值 (0-255)。
            inpaint_radius (int): 图像修复修补的圆形邻域半径。
        """
        self.config = config_manager
        
        # 参数从全局配置中加载，防止硬编码
        self.threshold = threshold if threshold is not None else int(self.config.get("processors.reflection_removal.default_threshold", 240))
        self.radius = inpaint_radius if inpaint_radius is not None else int(self.config.get("processors.reflection_removal.default_inpaint_radius", 5))

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        # 1. 转换为单通道进行亮度阈值捕获
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image
            
        # 2. 构建反光区域掩膜 (Mask)
        # 高于阈值的区域判定为反光白斑
        _, mask = cv2.threshold(gray, self.threshold, 255, cv2.THRESH_BINARY)
        
        # 对掩膜进行适度膨胀操作，使边界更加平滑，覆盖反光过渡边缘
        morph_ksize = int(self.config.get("processors.reflection_removal.morph_kernel_size", 3))
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (morph_ksize, morph_ksize))
        iterations = int(self.config.get("processors.reflection_removal.dilate_iterations", 1))
        dilated_mask = cv2.dilate(mask, kernel, iterations=iterations)
        
        # 如果反光像素极其稀少（即没有反光），直接跳过修复，节约计算开销
        if cv2.countNonZero(dilated_mask) == 0:
            return image
            
        # 3. 执行 OpenCV 数字图像修补算法 (Telea 或 Navier-Stokes)
        # 支持彩色或灰度图像的在轨无缝修补
        inpainted = cv2.inpaint(image, dilated_mask, inpaintRadius=self.radius, flags=cv2.INPAINT_NS)
        
        return inpainted
