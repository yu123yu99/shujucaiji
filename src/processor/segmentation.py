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


class InteractiveGrabCutService:
    """
    交互式 GrabCut 分割服务，提供由 BBox 或点击 (Clicks) 引导的图像前景提取多边形点集服务。
    """
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager

    def run_segmentation(self, img: np.ndarray, bbox: list = None, clicks: list = None) -> list:
        if img is None:
            raise ValueError("Input image is None")

        h, w = img.shape[:2]

        # 初始化 mask 和临时模型数据结构
        mask = np.zeros((h, w), dtype=np.uint8)
        bgd_model = np.zeros((1, 65), dtype=np.float64)
        fgd_model = np.zeros((1, 65), dtype=np.float64)

        # 动态从全局配置读取参数，杜绝硬编码
        iter_count = self.config.get("processors.grabcut.default_iter_count", 5)

        mode = cv2.GC_INIT_WITH_RECT
        rect = (0, 0, w, h)

        # 1. 尝试使用 Bounding Box 初始化
        if bbox and len(bbox) == 4:
            ymin, xmin, ymax, xmax = bbox
            x1 = max(0, min(w - 1, int(xmin * w)))
            y1 = max(0, min(h - 1, int(ymin * h)))
            x2 = max(0, min(w - 1, int(xmax * w)))
            y2 = max(0, min(h - 1, int(ymax * h)))
            rect = (x1, y1, max(1, x2 - x1), max(1, y2 - y1))
        else:
            # 如果没有传入 BBox 且有点击，我们使用 Mask 模式
            if clicks:
                mode = cv2.GC_INIT_WITH_MASK
                # 将整张图的掩码默认设为 PR_BGD (可能背景)
                mask.fill(cv2.GC_PR_BGD)
            else:
                # 默认自适应 BBox 比例选区
                margin_ratio = self.config.get("processors.grabcut.default_margin_ratio", 0.05)
                margin_w = max(1, int(w * margin_ratio))
                margin_h = max(1, int(h * margin_ratio))
                rect = (margin_w, margin_h, w - 2 * margin_w, h - 2 * margin_h)

        # 2. 合并 Clicks 交互点进行前景/背景的微调指导
        if clicks:
            for click in clicks:
                cx = max(0, min(w - 1, int(click["x"] * w)))
                cy = max(0, min(h - 1, int(click["y"] * h)))
                is_fg = click.get("is_foreground", True)

                # 以点击坐标点为中心圆绘制种子区
                radius = max(2, int(min(h, w) * 0.015))
                val = cv2.GC_FGD if is_fg else cv2.GC_BGD
                cv2.circle(mask, (cx, cy), radius, val, -1)

                if not bbox:
                    mode = cv2.GC_INIT_WITH_MASK

        # 3. 运行 OpenCV 物理分割求解器
        if mode == cv2.GC_INIT_WITH_RECT:
            cv2.grabCut(img, mask, rect, bgd_model, fgd_model, iter_count, mode=cv2.GC_INIT_WITH_RECT)
        else:
            cv2.grabCut(img, mask, None, bgd_model, fgd_model, iter_count, mode=cv2.GC_INIT_WITH_MASK)

        # 4. 根据掩码提取出最终前景区域并寻找轮廓
        bin_mask = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
        contours, _ = cv2.findContours(bin_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        polygons = []
        epsilon_ratio = self.config.get("processors.polygon_segmentation.default_epsilon_ratio", 0.02)
        min_area = self.config.get("processors.polygon_segmentation.default_min_area", 100.0)

        for contour in contours:
            if cv2.contourArea(contour) < min_area:
                continue

            epsilon = epsilon_ratio * cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, epsilon, True)

            pts = []
            for pt in approx:
                px, py = pt[0]
                # 归一化输出
                pts.append([float(px / w), float(py / h)])

            if len(pts) >= 3:
                polygons.append(pts)

        return polygons


class InteractiveSegmentationService:
    """
    通用交互式图像前景分割服务。
    支持传统的 GrabCut 算子与深度学习 SAM 本地 ONNX 算子。
    内置优雅的自愈熔断机制，若 SAM 模型不可用或执行失败，则自动降级到 GrabCut 分割。
    """
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        self._sam_service = None
        self._sam_initialized = False

    def _init_sam(self):
        if self._sam_initialized:
            return
        try:
            from src.inference.sam_adapter import SAMModelAdapter
            self._sam_service = SAMModelAdapter(self.config)
            logger = logging.getLogger(__name__)
            logger.info("SAM model adapter successfully initialized for interactive segmentation.")
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"SAM model adapter initialization failed: {e}. Fallback to GrabCut will be active.")
            self._sam_service = None
        self._sam_initialized = True

    def run_segmentation(self, img: np.ndarray, bbox: list = None, clicks: list = None, algorithm: str = "grabcut") -> dict:
        """
        运行交互式多边形分割。
        """
        if algorithm == "sam":
            self._init_sam()
            if self._sam_service is not None:
                try:
                    polygons = self._sam_service.predict_segmentation(img, bbox=bbox, clicks=clicks)
                    return {
                        "status": "success",
                        "polygons": polygons,
                        "algorithm_used": "sam"
                    }
                except Exception as e:
                    import logging
                    logger = logging.getLogger(__name__)
                    logger.warning(f"SAM segmentation execution error: {e}. Falling back to GrabCut.")

        # 使用传统的 GrabCut 作为稳定兜底机制
        grabcut_service = InteractiveGrabCutService(self.config)
        polygons = grabcut_service.run_segmentation(img, bbox=bbox, clicks=clicks)
        return {
            "status": "success",
            "polygons": polygons,
            "algorithm_used": "grabcut",
            "warning": "SAM model execution failed or not loaded, fallback to GrabCut applied." if algorithm == "sam" else None
        }
