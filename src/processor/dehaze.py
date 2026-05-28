import cv2
import numpy as np
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class DehazingProcessor(BaseImageProcessor):
    """
    单幅图像暗通道先验去雾处理器 (Single Image Dehazing based on DCP)。
    能有效去除由于雾霾、烟尘引起的低对比度和细节模糊，大幅提高图像的清晰度和饱和度。
    """
    
    def __init__(self, config_manager: ConfigManager, omega: float = None, tmin: float = None):
        self.config = config_manager
        # 去雾保留因子 (通常为 0.95, 保留适量的雾使深度图更自然)
        self.omega = omega if omega is not None else float(self.config.get("processors.dehazing.default_omega", 0.95))
        self.tmin = tmin if tmin is not None else float(self.config.get("processors.dehazing.default_tmin", 0.1))
        
        # 抽取的所有硬编码配置，均从配置文件读取
        self.dark_channel_size = int(self.config.get("processors.dehazing.dark_channel_size", 15))
        self.top_pixels_ratio = float(self.config.get("processors.dehazing.top_pixels_ratio", 0.001))
        self.bilateral_d = int(self.config.get("processors.dehazing.bilateral_d", 9))
        self.bilateral_sigma_color = float(self.config.get("processors.dehazing.bilateral_sigma_color", 0.1))
        self.bilateral_sigma_space = float(self.config.get("processors.dehazing.bilateral_sigma_space", 15.0))

    def _get_dark_channel(self, img: np.ndarray, size: int = None) -> np.ndarray:
        """
        获取暗通道图像。取局部窗口内的通道最小值。
        """
        if size is None:
            size = self.dark_channel_size
            
        # 兼容单通道灰度图
        if len(img.shape) == 3:
            min_channel = np.min(img, axis=2)
        else:
            min_channel = img
        # 执行矩形局部窗口内最小值滤波（腐蚀操作）
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (size, size))
        dark_channel = cv2.erode(min_channel, kernel)
        return dark_channel

    def _estimate_atmospheric_light(self, img: np.ndarray, dark_channel: np.ndarray) -> np.ndarray:
        """
        估算全局大气光 A。
        """
        h, w = dark_channel.shape
        num_pixels = h * w
        # 0.1% 像素数，使用从配置加载的比例
        num_top = max(1, int(num_pixels * self.top_pixels_ratio))
        
        # 展平后排序，找到前 0.1% 的阈值
        flat_dark = dark_channel.flatten()
        indices = np.argsort(flat_dark)[-num_top:]
        
        # 兼容单通道灰度图的维度变换
        if len(img.shape) == 3:
            flat_img = img.reshape(num_pixels, 3)
            # 在这前 0.1% 的最暗通道点里寻找原图亮度（均值）最大的像素
            best_pixel = flat_img[indices[0]]
            best_brightness = np.mean(best_pixel)
            
            for idx in indices:
                pixel = flat_img[idx]
                brightness = np.mean(pixel)
                if brightness > best_brightness:
                    best_brightness = brightness
                    best_pixel = pixel
            return best_pixel
        else:
            flat_img = img.flatten()
            best_pixel = flat_img[indices[0]]
            best_brightness = best_pixel
            
            for idx in indices:
                pixel = flat_img[idx]
                if pixel > best_brightness:
                    best_brightness = pixel
                    best_pixel = pixel
            return np.array([best_pixel], dtype=np.float32)

    def _estimate_transmission(self, img: np.ndarray, A: np.ndarray, omega: float) -> np.ndarray:
        """
        估算粗透射率。
        """
        # 将原图归一化处理 (I / A)，兼容单通道
        if len(img.shape) == 3:
            norm_img = np.empty_like(img, dtype=np.float32)
            for i in range(3):
                # 防止 A 中有 0 导致除以零错误
                norm_img[:, :, i] = img[:, :, i].astype(np.float32) / max(A[i], 1.0)
        else:
            norm_img = img.astype(np.float32) / max(A[0], 1.0)
            
        # 估算归一化图的暗通道作为透射估算，使用配置的窗口尺寸
        norm_dark = self._get_dark_channel(norm_img, size=self.dark_channel_size)
        transmission = 1.0 - omega * norm_dark
        return transmission

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        # 1. 备份并转换为浮点数 [0, 255]
        img_work = image.astype(np.float32)
        
        # 2. 获取暗通道
        dark = self._get_dark_channel(image, size=self.dark_channel_size)
        
        # 3. 估计大气光 A
        A = self._estimate_atmospheric_light(img_work, dark)
        
        # 4. 估计透射率 t
        t = self._estimate_transmission(img_work, A, self.omega)
        
        # 5. 保边滤波：使用双边滤波(Bilateral Filter)对透射率图进行降噪，消解块状效应
        t_smooth = cv2.bilateralFilter(
            t, 
            d=self.bilateral_d, 
            sigmaColor=self.bilateral_sigma_color, 
            sigmaSpace=self.bilateral_sigma_space
        )
        
        # 限制透射率不小于 tmin，以防分母太小导致爆色
        t_smooth = np.maximum(t_smooth, self.tmin)
        
        # 6. 重建去雾图像 J = (I - A) / t + A，兼容单通道
        if len(image.shape) == 3:
            dehazed = np.empty_like(img_work)
            for i in range(3):
                dehazed[:, :, i] = (img_work[:, :, i] - A[i]) / t_smooth + A[i]
        else:
            dehazed = (img_work - A[0]) / t_smooth + A[0]
            
        # 限制到合法像素区间并转回 uint8
        dehazed = np.clip(dehazed, 0, 255).astype(np.uint8)
        
        return dehazed
