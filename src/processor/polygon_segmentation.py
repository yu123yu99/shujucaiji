import cv2
import numpy as np
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class PolygonSegmentationProcessor(BaseImageProcessor):
    """
    基于轮廓提取与 Ramer-Douglas-Peucker (RDP) 算法的多边形分割与逼近处理器。
    它能自动提取图像中物体的边缘轮廓，并将其简化为稀疏的多边形顶点，
    以半透明面罩和高亮顶点形式在图像上渲染，呈现极其炫酷的视觉多边形分割效果。
    """
    
    def __init__(self, config_manager: ConfigManager, epsilon_ratio: float = None, min_area: float = None, draw_contours: bool = None):
        self.config = config_manager
        # 逼近精度系数，该值越小，逼近多边形越接近真实轮廓（顶点越多）；值越大，多边形越简化（顶点越少）
        self.epsilon_ratio = epsilon_ratio if epsilon_ratio is not None else self.config.get("processors.polygon_segmentation.default_epsilon_ratio", 0.02)
        # 过滤小噪声轮廓的面积阈值
        self.min_area = min_area if min_area is not None else self.config.get("processors.polygon_segmentation.default_min_area", 100.0)
        # 是否在图像上进行炫酷的多边形及顶点渲染
        self.draw_contours = draw_contours if draw_contours is not None else self.config.get("processors.polygon_segmentation.default_draw_contours", True)

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        h, w = image.shape[:2]
        # 1. 复制原图用于绘制渲染
        output_image = image.copy()
        
        # 2. 预处理：转灰度，高斯模糊去噪
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        
        # 3. 阈值化：使用大津自适应二值化算法，分离前背景
        _, binary = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        
        # 4. 寻找外部轮廓
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        # 创建一个掩膜用于绘制半透明填充
        mask = np.zeros_like(image)
        
        polygons_found = []
        for contour in contours:
            # 计算轮廓面积，过滤过小的噪点区域
            area = cv2.contourArea(contour)
            if area < self.min_area:
                continue
                
            # 5. 计算周长，并进行多边形逼近 (RDP 算法)
            peri = cv2.arcLength(contour, True)
            epsilon = self.epsilon_ratio * peri
            approx = cv2.approxPolyDP(contour, epsilon, True)
            
            polygons_found.append(approx)
            
        if self.draw_contours and polygons_found:
            # 6. 在 mask 上绘制半透明的多边形填充（这里用紫色/靛蓝色混合作为炫酷视觉）
            # 靛蓝 RGB (99, 102, 241) 转换为 BGR 为 (241, 102, 99)
            cv2.drawContours(mask, polygons_found, -1, (241, 102, 99), -1)
            
            # 混合半透明蒙版到原图
            cv2.addWeighted(mask, 0.4, output_image, 0.6, 0, output_image)
            
            # 7. 绘制多边形的外框线与端点（顶点）
            # 绘制亮紫色边界线
            cv2.drawContours(output_image, polygons_found, -1, (255, 0, 255), 2)
            
            # 绘制多边形的所有特征顶点，并在顶点处标注红色小圆点
            for approx in polygons_found:
                for point in approx:
                    x, y = point[0]
                    cv2.circle(output_image, (x, y), 4, (0, 0, 255), -1)
                    cv2.circle(output_image, (x, y), 5, (255, 255, 255), 1)
                    
        return output_image
