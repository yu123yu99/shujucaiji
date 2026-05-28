import cv2
import numpy as np
from typing import Optional
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class HoughCirclesProcessor(BaseImageProcessor):
    """
    霍夫圆变换检测处理器。
    在给定的图像上识别圆形特征结构，并根据配置在图上绘制标注，或者对检测出的最大圆形区域进行矩形裁剪。
    所有默认超参数均从 ConfigManager 动态获取，绝对严禁硬编码。
    """
    
    def __init__(self, 
                 config_manager: ConfigManager, 
                 dp: Optional[float] = None,
                 min_dist: Optional[float] = None,
                 param1: Optional[float] = None,
                 param2: Optional[float] = None,
                 min_radius: Optional[int] = None,
                 max_radius: Optional[int] = None,
                 mode: str = "draw"):  # "draw" 渲染画图, "crop" 裁剪最大圆区域
        """
        Args:
            config_manager (ConfigManager): 全局配置管理器。
            dp (float): 累加器图像分辨率与输入图像分辨率之比的倒数。
            min_dist (float): 检测到的圆的圆心之间的最小距离（防止邻域假阳性圆重叠）。
            param1 (float): Canny 边缘检测的高阈值，低阈值自动设为其 1/2。
            param2 (float): 圆心检测阶段的累加器投票数阈值。值越小，误检越多；值越大，漏检越多。
            min_radius (int): 圆的最小半径（像素）。
            max_radius (int): 圆的最大半径（像素）。
            mode (str): 处理模式，'draw' 为绘制圆形叠加层，'crop' 为裁剪出包含最大圆形的矩形子图。
        """
        self.config = config_manager
        
        # 参数从全局配置中读取，禁止硬编码
        self.dp = dp if dp is not None else float(self.config.get("processors.hough_circles.default_dp", 1.0))
        self.min_dist = min_dist if min_dist is not None else float(self.config.get("processors.hough_circles.default_min_dist", 50.0))
        self.param1 = param1 if param1 is not None else float(self.config.get("processors.hough_circles.default_param1", 100.0))
        self.param2 = param2 if param2 is not None else float(self.config.get("processors.hough_circles.default_param2", 30.0))
        self.min_radius = min_radius if min_radius is not None else int(self.config.get("processors.hough_circles.default_min_radius", 10))
        self.max_radius = max_radius if max_radius is not None else int(self.config.get("processors.hough_circles.default_max_radius", 200))
        
        self.blur_ksize = int(self.config.get("processors.hough_circles.blur_kernel_size", 5))
        self.draw_circle_color = tuple(self.config.get("processors.hough_circles.draw_circle_color", [34, 197, 94]))
        self.draw_circle_thickness = int(self.config.get("processors.hough_circles.draw_circle_thickness", 2))
        self.draw_center_color = tuple(self.config.get("processors.hough_circles.draw_center_color", [0, 0, 255]))
        self.draw_center_radius = int(self.config.get("processors.hough_circles.draw_center_radius", 2))
        self.draw_center_thickness = int(self.config.get("processors.hough_circles.draw_center_thickness", 3))
        
        self.mode = mode.lower()
        if self.mode not in ["draw", "crop"]:
            self.mode = "draw"

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        # 1. 转换为灰度图
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            # 克隆备份原彩图，防止污染输入数据
            processed = image.copy()
        else:
            gray = image
            # 单通道图转换成三通道以画出绿色框
            processed = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
            
        # 2. 内建中值滤波或高斯平滑以降噪，消除虚假的高频边缘细节影响
        blurred = cv2.medianBlur(gray, self.blur_ksize)
        
        # 3. 霍夫圆变换提取圆
        circles = cv2.HoughCircles(
            blurred, 
            cv2.HOUGH_GRADIENT, 
            dp=self.dp, 
            minDist=self.min_dist,
            param1=self.param1, 
            param2=self.param2, 
            minRadius=self.min_radius, 
            maxRadius=self.max_radius
        )
        
        # 4. 判断并按模式处理
        if circles is not None:
            # 四舍五入取整坐标
            circles = np.uint16(np.around(circles))
            
            # A. 绘图模式: 绘制亮绿色圆弧圈和红心
            if self.mode == "draw":
                for circle in circles[0, :]:
                    center_x, center_y, radius = circle[0], circle[1], circle[2]
                    # 绘制圆形轮廓 (亮紫色/或亮绿色)
                    cv2.circle(processed, (center_x, center_y), radius, self.draw_circle_color, self.draw_circle_thickness)
                    # 绘制圆心
                    cv2.circle(processed, (center_x, center_y), self.draw_center_radius, self.draw_center_color, self.draw_center_thickness)
                return processed
                
            # B. 裁剪模式: 寻找面积/半径最大的圆，并将其最小外接正方形框剪裁出来
            elif self.mode == "crop":
                # 寻找半径最大的圆
                max_circle = max(circles[0, :], key=lambda c: c[2])
                cx, cy, r = int(max_circle[0]), int(max_circle[1]), int(max_circle[2])
                
                h_orig, w_orig = image.shape[:2]
                
                # 计算包围框边界，限制不能越过原图尺寸
                xmin = max(0, cx - r)
                ymin = max(0, cy - r)
                xmax = min(w_orig, cx + r)
                ymax = min(h_orig, cy + r)
                
                # 裁剪子图返回
                cropped = image[ymin:ymax, xmin:xmax]
                return cropped
                
        # 5. 若未检测到任何圆，退化原样返回，确保算子高一致性不中断管道
        return image
