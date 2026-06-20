import os
import cv2
import numpy as np
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor
from src.processor.histogram import HistogramEqualizationProcessor

class HistogramMatchingProcessor(BaseImageProcessor):
    """
    直方图规定化（匹配）处理器。
    将输入图像的直方图形状映射到指定参考图像的直方图上，用以统一批次光照和色调。
    完全参数化配置，严禁硬编码。
    """

    def __init__(self, config_manager: ConfigManager, reference_path: str = None):
        self.config = config_manager
        # 从配置中读取默认参考图路径
        self.reference_path = reference_path or self.config.get("processors.histogram_matching.default_reference_path")
        self.fallback_processor = HistogramEqualizationProcessor(self.config)

    def _match_channel(self, src_channel: np.ndarray, ref_channel: np.ndarray) -> np.ndarray:
        """单通道直方图匹配算法"""
        # 1. 计算源通道的直方图与累积分布函数 (CDF)
        src_hist, _ = np.histogram(src_channel.flatten(), 256, [0, 256])
        src_cdf = src_hist.cumsum()
        src_cdf_normalized = src_cdf * 255.0 / src_cdf[-1]

        # 2. 计算参考通道的直方图与 CDF
        ref_hist, _ = np.histogram(ref_channel.flatten(), 256, [0, 256])
        ref_cdf = ref_hist.cumsum()
        ref_cdf_normalized = ref_cdf * 255.0 / ref_cdf[-1]

        # 3. 建立源 CDF 到参考 CDF 的灰度映射表
        lookup_table = np.zeros(256, dtype=np.uint8)
        for i in range(256):
            # 寻找与源灰度 i 的 CDF 最接近的参考灰度值 j
            diff = np.abs(ref_cdf_normalized - src_cdf_normalized[i])
            lookup_table[i] = diff.argmin()

        return cv2.LUT(src_channel, lookup_table)

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")

        # 1. 容错检查：支持直接传入 np.ndarray 图像对象（在 DAG 拓扑流水线中）
        if isinstance(self.reference_path, np.ndarray):
            ref_img = self.reference_path
        else:
            if not self.reference_path or not isinstance(self.reference_path, str) or not os.path.exists(self.reference_path):
                print(f"Warning: Reference image {self.reference_path} not found. Fallback to histogram equalization.")
                return self.fallback_processor.process(image)

            ref_img = cv2.imread(self.reference_path)
        if ref_img is None:
            print("Warning: Failed to load reference image. Fallback to histogram equalization.")
            return self.fallback_processor.process(image)

        # 2. 对多通道彩色图像进行分通道直方图规定化
        if len(image.shape) == 3 and image.shape[2] == 3:
            # 确保参考图也为 3 通道
            if len(ref_img.shape) != 3 or ref_img.shape[2] != 3:
                ref_img = cv2.cvtColor(ref_img, cv2.COLOR_GRAY2BGR)

            matched_channels = []
            for ch in range(3):
                matched = self._match_channel(image[:, :, ch], ref_img[:, :, ch])
                matched_channels.append(matched)
            return cv2.merge(matched_channels)

        # 3. 单通道灰度图直方图规定化
        else:
            if len(ref_img.shape) == 3:
                ref_gray = cv2.cvtColor(ref_img, cv2.COLOR_BGR2GRAY)
            else:
                ref_gray = ref_img
            return self._match_channel(image, ref_gray)
