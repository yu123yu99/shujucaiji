import cv2
import numpy as np
from src.config.config_manager import ConfigManager

class ImageQualityFilter:
    """
    通用图像质量过滤器。
    支持对图像的尺寸、宽高比、清晰度（拉普拉斯方差）、信息熵等指标进行校验。
    """
    def __init__(self, config: ConfigManager):
        self.config = config

    def _quality_value(self, name: str, default):
        mode = str(self.config.get("crawler.quality_filter.mode", "standard") or "standard").strip()
        if mode and mode != "standard":
            mode_value = self.config.get(f"crawler.quality_filter.modes.{mode}.{name}")
            if mode_value is not None:
                return mode_value
        return self.config.get(f"crawler.quality_filter.{name}", default)

    def check_quality(self, img: np.ndarray) -> bool:
        """
        校验内存中图像的质量。
        """
        enabled = self.config.get("crawler.quality_filter.enabled")
        if enabled is not None:
            if isinstance(enabled, bool):
                if not enabled:
                    return True
            elif str(enabled).strip().lower() in ("0", "false", "no", "off"):
                return True

        if img is None:
            return False

        try:
            h, w = img.shape[:2]

            # 1. 尺寸过滤
            min_width = int(self._quality_value("min_width", 100))
            min_height = int(self._quality_value("min_height", 100))
            if w < min_width or h < min_height:
                print(f"[Quality Filter] Image size too small: {w}x{h} (min required: {min_width}x{min_height})")
                return False

            # 2. 宽高比异常过滤 (过扁或过窄)
            max_aspect_ratio = float(self._quality_value("max_aspect_ratio", 5.0))
            aspect_ratio = w / h
            if aspect_ratio > max_aspect_ratio or (1.0 / aspect_ratio) > max_aspect_ratio:
                print(f"[Quality Filter] Extreme aspect ratio: {aspect_ratio:.2f} (max allowed aspect ratio: {max_aspect_ratio})")
                return False

            # 转换为灰度图以进行清晰度和纯色检测
            if len(img.shape) == 3:
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            else:
                gray = img

            # 3. 模糊度过滤 (Laplacian Variance)
            blur_threshold = float(self._quality_value("blur_threshold", 50.0))
            laplacian_var = cv2.Laplacian(gray, cv2.CV_64F).var()
            if laplacian_var < blur_threshold:
                print(f"[Quality Filter] Image too blurry: Laplacian variance {laplacian_var:.2f} < threshold {blur_threshold}")
                return False

            # 4. 纯色图过滤 (Shannon Entropy)
            entropy_threshold = float(self._quality_value("entropy_threshold", 2.0))
            hist = cv2.calcHist([gray], [0], None, [256], [0, 256])
            hist = hist.ravel() / hist.sum()
            hist = hist[hist > 0]
            entropy = -np.sum(hist * np.log2(hist))
            if entropy < entropy_threshold:
                print(f"[Quality Filter] Low entropy (solid color): entropy {entropy:.2f} < threshold {entropy_threshold}")
                return False

            return True
        except Exception as e:
            print(f"[Quality Filter] Error checking image quality: {e}")
            return False

    def check_file_quality(self, local_path: str) -> bool:
        """
        校验本地图像文件的质量。
        """
        try:
            img = cv2.imread(local_path)
            return self.check_quality(img)
        except Exception as e:
            print(f"[Quality Filter] Error reading/checking file quality: {e}")
            return False
