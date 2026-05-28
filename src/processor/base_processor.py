from abc import ABC, abstractmethod
import numpy as np

class BaseImageProcessor(ABC):
    """
    图像处理器基类，定义图像处理的统一接口。
    每个图像预处理算子（如二值化、滤波）都继承此类。
    """
    
    @abstractmethod
    def process(self, image: np.ndarray) -> np.ndarray:
        """
        对输入的图像进行处理并返回处理后的图像。
        
        Args:
            image (np.ndarray): 输入图像 (OpenCV格式: HWC BGR 或 HW Gray)。
            
        Returns:
            np.ndarray: 处理后的图像。
        """
        pass
