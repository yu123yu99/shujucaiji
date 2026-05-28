import cv2
import numpy as np
from typing import List, Optional
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class PerspectiveTransformProcessor(BaseImageProcessor):
    """
    透视变换（倾斜校正）处理器。
    根据 4 个顶点的坐标，自动将倾斜的局部区域拉伸并矫正为标准的矩形输出。
    所有默认超参数均从 ConfigManager 动态获取，绝对严禁硬编码。
    """
    
    def __init__(self, 
                 config_manager: ConfigManager, 
                 src_points: Optional[List[List[float]]] = None,
                 width: Optional[int] = None, 
                 height: Optional[int] = None):
        """
        Args:
            config_manager (ConfigManager): 全局配置管理器。
            src_points (List[List[float]]): 4个源顶点坐标，顺序通常为：左上、右上、右下、左下。
                                           支持归一化比例坐标 (0.0~1.0) 和 物理像素坐标。
            width (int): 输出拉伸校正后的图像宽度。
            height (int): 输出拉伸校正后的图像高度。
        """
        self.config = config_manager
        self.src_points = src_points
        
        # 目标宽度与高度，若未传参则从 config.yaml 读取默认配置，防硬编码
        self.width = width if width is not None else self.config.get("processors.perspective_transform.default_width", 640)
        self.height = height if height is not None else self.config.get("processors.perspective_transform.default_height", 480)

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        h_orig, w_orig = image.shape[:2]
        
        # 1. 确定 4 个源控制点坐标，顺序约定为: [左上, 右上, 右下, 左下]
        if not self.src_points or len(self.src_points) != 4:
            # 如果未提供控制点，降级为默认的图像完整边界，等价于原图映射
            src_pts = np.float32([[0, 0], [w_orig - 1, 0], [w_orig - 1, h_orig - 1], [0, h_orig - 1]])
        else:
            # 自动支持归一化相对坐标还原为绝对物理像素坐标
            pts = []
            for pt in self.src_points:
                px = pt[0] * w_orig if pt[0] <= 1.0 else pt[0]
                py = pt[1] * h_orig if pt[1] <= 1.0 else pt[1]
                pts.append([px, py])
            src_pts = np.float32(pts)
            
        # 2. 定义拉伸校正后的目标图像 4 个对应边界顶点坐标
        dst_pts = np.float32([
            [0, 0],
            [self.width - 1, 0],
            [self.width - 1, self.height - 1],
            [0, self.height - 1]
        ])
        
        # 3. 计算透视变换矩阵 (3x3 Matrix)
        transform_matrix = cv2.getPerspectiveTransform(src_pts, dst_pts)
        
        # 4. 执行透视投影仿射变换
        warped_image = cv2.warpPerspective(image, transform_matrix, (self.width, self.height))
        
        return warped_image
