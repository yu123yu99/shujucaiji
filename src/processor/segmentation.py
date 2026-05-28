import cv2
import numpy as np
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class GrabCutProcessor(BaseImageProcessor):
    """
    GrabCut 主体前景分割与抠图处理器。
    使用高图割模型迭代求解前背景概率，自动剥离核心目标与背景，将背景设为纯黑（或透明）。
    """
    
    def __init__(self, config_manager: ConfigManager, margin_ratio: float = None, iter_count: int = None):
        self.config = config_manager
        self.margin_ratio = margin_ratio if margin_ratio is not None else self.config.get("processors.grabcut.default_margin_ratio", 0.05)
        self.iter_count = iter_count if iter_count is not None else self.config.get("processors.grabcut.default_iter_count", 5)

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        h, w = image.shape[:2]
        
        # 1. 自动生成边界选框，假定边缘 5% 为背景，中间 90% 覆盖主体前景
        margin_w = max(1, int(w * self.margin_ratio))
        margin_h = max(1, int(h * self.margin_ratio))
        rect = (margin_w, margin_h, w - 2 * margin_w, h - 2 * margin_h)
        
        # 2. 初始化 GrabCut 所需的掩码及背景/前景临时模型数据矩阵
        mask = np.zeros((h, w), dtype=np.uint8)
        bgd_model = np.zeros((1, 65), dtype=np.float64)
        fgd_model = np.zeros((1, 65), dtype=np.float64)
        
        # 3. 运行 OpenCV GrabCut 算法 (基于 Rect 初始化模式)
        try:
            cv2.grabCut(image, mask, rect, bgd_model, fgd_model, self.iter_count, mode=cv2.GC_INIT_WITH_RECT)
        except Exception as e:
            # 异常时返回原图，防闪退
            print(f"GrabCut execution error: {e}")
            return image
            
        # 4. 根据计算出的 mask 进行分类过滤
        # 掩码中：0-确信背景，2-可能背景。 我们将其全部筛除，只保留 1-确信前景，3-可能前景
        # 将分类结果映射为二进制掩码 0 或 1
        bin_mask = np.where((mask == cv2.GC_PR_BGD) | (mask == cv2.GC_BGD), 0, 1).astype(np.uint8)
        
        # 5. 将掩码与原图相乘进行主体剥离 (前景抠图，背景变为纯黑)
        segmented_img = image * bin_mask[:, :, np.newaxis]
        
        return segmented_img
