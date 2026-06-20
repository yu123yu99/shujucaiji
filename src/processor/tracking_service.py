import os
import cv2
import numpy as np
from typing import List, Dict, Any

class VideoFrameTrackerService:
    """
    视频帧跨帧标注追踪传播服务。
    使用 OpenCV Tracker (默认 KCF) 进行 2D 目标检测框的高精准时序传播；
    集成基于“稠密光流（Farneback）”的非刚性多边形顶点翘曲传播算法，以及 HSV 直方图漂移诊断机制。
    若 OpenCV 对应模块不可用，将自动降级为直接复制传播，确保平台高可用。
    """

    def __init__(self, config=None):
        self.config = config

    def propagate_annotations(self, src_img_path: str, dst_img_path: str, annotations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not annotations:
            return []

        # 1. 物理存在性校验
        if not os.path.exists(src_img_path) or not os.path.exists(dst_img_path):
            print(f"[Tracker Warning] Physical frame file missing: {src_img_path} or {dst_img_path}. Falling back to copy.")
            return self._fallback_copy(annotations)

        src_img = cv2.imread(src_img_path)
        dst_img = cv2.imread(dst_img_path)

        if src_img is None or dst_img is None:
            print("[Tracker Warning] Failed to decode image frames. Falling back to copy.")
            return self._fallback_copy(annotations)

        src_h, src_w = src_img.shape[:2]
        dst_h, dst_w = dst_img.shape[:2]

        tracked_results = []

        for ann in annotations:
            label = ann.get("label")
            box = ann.get("box")  # 格式: [ymin, xmin, ymax, xmax]
            polygon = ann.get("polygon")

            # 若只有多边形但缺失边界框，则依据多边形顶点动态生成紧包围盒
            if polygon and (not box or len(box) != 4):
                try:
                    poly_arr = np.array(polygon)
                    xmin_norm = float(np.min(poly_arr[:, 0]))
                    ymin_norm = float(np.min(poly_arr[:, 1]))
                    xmax_norm = float(np.max(poly_arr[:, 0]))
                    ymax_norm = float(np.max(poly_arr[:, 1]))
                    box = [ymin_norm, xmin_norm, ymax_norm, xmax_norm]
                except Exception:
                    pass

            if not box or len(box) != 4:
                # 仅包含多边形等非 bbox 标注，降级复制
                tracked_results.append(ann.copy())
                continue

            ymin_norm, xmin_norm, ymax_norm, xmax_norm = box

            # 转为绝对像素坐标
            x = int(xmin_norm * src_w)
            y = int(ymin_norm * src_h)
            w = int((xmax_norm - xmin_norm) * src_w)
            h = int((ymax_norm - ymin_norm) * src_h)

            # 防御性范围限幅
            x = max(0, min(src_w - 1, x))
            y = max(0, min(src_h - 1, y))
            w = max(1, min(src_w - x, w))
            h = max(1, min(src_h - y, h))

            try:
                tracker = None
                # 支持 Legacy OpenCV 以及新版 OpenCV Tracker 模块
                if hasattr(cv2, "TrackerKCF_create"):
                    tracker = cv2.TrackerKCF_create()
                elif hasattr(cv2, "legacy") and hasattr(cv2.legacy, "TrackerKCF_create"):
                    tracker = cv2.legacy.TrackerKCF_create()
                elif hasattr(cv2, "TrackerMIL_create"):
                    tracker = cv2.TrackerMIL_create()

                if tracker is None:
                    raise AttributeError("No suitable tracker found in cv2 module.")

                success_init = tracker.init(src_img, (x, y, w, h))
                if not success_init:
                    raise ValueError("Tracker initialization failed.")

                success_update, new_bbox = tracker.update(dst_img)
                if success_update:
                    tx, ty, tw, th = new_bbox

                    # 重新归一化坐标并裁剪到 [0.0, 1.0] 范围内
                    t_xmin = max(0.0, min(1.0, float(tx) / dst_w))
                    t_ymin = max(0.0, min(1.0, float(ty) / dst_h))
                    t_xmax = max(0.0, min(1.0, float(tx + tw) / dst_w))
                    t_ymax = max(0.0, min(1.0, float(ty + th) / dst_h))

                    new_ann = ann.copy()
                    new_ann["box"] = [t_ymin, t_xmin, t_ymax, t_xmax]

                    # 优化：多边形顶点优先使用 SAM 引导的跨帧高精追踪，或降级到稠密光流自适应变形翘曲
                    if polygon:
                        try:
                            self._init_sam()
                            if getattr(self, "_sam_service", None) is not None:
                                new_poly = self._propagate_polygon_via_sam(src_img, dst_img, polygon, box)
                            else:
                                new_poly = self._propagate_polygon_via_flow(src_img, dst_img, polygon)
                            new_ann["polygon"] = new_poly

                            # 依据翘曲后的多边形精确重绘 bounding box 边界
                            poly_arr = np.array(new_poly)
                            t_xmin = float(np.min(poly_arr[:, 0]))
                            t_ymin = float(np.min(poly_arr[:, 1]))
                            t_xmax = float(np.max(poly_arr[:, 0]))
                            t_ymax = float(np.max(poly_arr[:, 1]))
                            new_ann["box"] = [t_ymin, t_xmin, t_ymax, t_xmax]
                        except Exception as flow_err:
                            print(f"[Tracker Warning] Tracking for polygon failed: {flow_err}. Falling back to shift.")
                            # 降级：仅平移多边形
                            dx = t_xmin - xmin_norm
                            dy = t_ymin - ymin_norm
                            new_poly = []
                            for pt in polygon:
                                new_poly.append([max(0.0, min(1.0, pt[0] + dx)), max(0.0, min(1.0, pt[1] + dy))])
                            new_ann["polygon"] = new_poly

                    # 主动学习：诊断跨帧追踪是否发生漂移或遮挡，并下发反馈置信度
                    is_drift = self._detect_drift(src_img, dst_img, box, new_ann["box"])
                    if is_drift:
                        new_ann["confidence"] = 0.45  # 显著降低置信度以提示主动学习精选微调
                        new_ann["is_ai_prelabeled"] = 1 # 标记为待精纠偏的 AI 预打标
                    else:
                        new_ann["confidence"] = ann.get("confidence", 0.9)

                    tracked_results.append(new_ann)
                else:
                    # 追踪更新失败，优雅原地复制
                    tracked_results.append(ann.copy())
            except Exception as e:
                # 异常自愈，降级复制
                print(f"[Tracker Warning] Propagation error: {e}. Falling back to copy.")
                tracked_results.append(ann.copy())

        return tracked_results

    def _init_sam(self):
        if getattr(self, "_sam_initialized", False):
            return
        self._sam_service = None
        if self.config:
            use_sam = self.config.get("tracking.use_sam_guided", True)
            if use_sam:
                try:
                    from src.inference.sam_adapter import SAMModelAdapter
                    self._sam_service = SAMModelAdapter(self.config)
                except Exception as e:
                    print(f"[Tracker Warning] Failed to initialize SAM model for tracking guidance: {e}")
        self._sam_initialized = True

    def _propagate_polygon_via_sam(self, src_img: np.ndarray, dst_img: np.ndarray, polygon: List[List[float]], box: List[float]) -> List[List[float]]:
        """使用 SAM (Segment Anything) ONNX 算子引导的高精度时序轮廓传播与修正"""
        try:
            # 1. 首先用光流推移得到粗略多边形轮廓作为先验
            est_poly = self._propagate_polygon_via_flow(src_img, dst_img, polygon)
            if not est_poly:
                return []

            dh, dw = dst_img.shape[:2]
            poly_pts = np.array([[int(pt[0] * dw), int(pt[1] * dh)] for pt in est_poly], dtype=np.int32)

            # 2. 采样前景交互点：计算多边形几何重心
            M = cv2.moments(poly_pts)
            if M["m00"] != 0:
                cx = float(M["m10"] / M["m00"]) / dw
                cy = float(M["m01"] / M["m00"]) / dh
            else:
                pts_arr = np.array(est_poly)
                cx = float(np.mean(pts_arr[:, 0]))
                cy = float(np.mean(pts_arr[:, 1]))

            clicks = [{"x": cx, "y": cy, "is_foreground": True}]

            # 3. 采样背景交互点：在边界框外侧左右边缘适当距离处采样
            ymin, xmin, ymax, xmax = box
            bg_left = max(0.0, xmin - 0.05)
            bg_right = min(1.0, xmax + 0.05)
            bg_y = (ymin + ymax) / 2.0

            clicks.append({"x": bg_left, "y": bg_y, "is_foreground": False})
            clicks.append({"x": bg_right, "y": bg_y, "is_foreground": False})

            # 4. 重新计算当前帧的估计边界框
            poly_arr = np.array(est_poly)
            est_xmin = float(np.min(poly_arr[:, 0]))
            est_ymin = float(np.min(poly_arr[:, 1]))
            est_xmax = float(np.max(poly_arr[:, 0]))
            est_ymax = float(np.max(poly_arr[:, 1]))
            est_box = [est_ymin, est_xmin, est_ymax, est_xmax]

            # 5. 调用 SAM 重新推理生成高精轮廓
            sam_polygons = self._sam_service.predict_segmentation(dst_img, bbox=est_box, clicks=clicks)
            if sam_polygons:
                return sam_polygons[0]
            return est_poly
        except Exception as e:
            print(f"[Tracker Warning] SAM-guided tracking failed: {e}. Falling back to flow.")
            return self._propagate_polygon_via_flow(src_img, dst_img, polygon)

    def _propagate_polygon_via_flow(self, src_img: np.ndarray, dst_img: np.ndarray, polygon: List[List[float]]) -> List[List[float]]:
        """基于稠密光流实现非刚性多边形顶点的高精度微翘曲传播"""
        if not polygon:
            return []
        h, w = src_img.shape[:2]
        src_gray = cv2.cvtColor(src_img, cv2.COLOR_BGR2GRAY)
        dst_gray = cv2.cvtColor(dst_img, cv2.COLOR_BGR2GRAY)

        # 稠密光流计算位移场
        flow = cv2.calcOpticalFlowFarneback(
            src_gray, dst_gray, None,
            pyr_scale=0.5, levels=3, winsize=15,
            iterations=3, poly_n=5, poly_sigma=1.2, flags=0
        )

        new_poly = []
        for pt in polygon:
            px, py = pt
            x_px = int(px * w)
            y_px = int(py * h)

            # 防越界保护
            x_px = max(0, min(w - 1, x_px))
            y_px = max(0, min(h - 1, y_px))

            # 按光流场位移向量“推移”多边形上的各局部顶点
            dx = flow[y_px, x_px, 0] / w
            dy = flow[y_px, x_px, 1] / h

            new_poly.append([
                max(0.0, min(1.0, float(px + dx))),
                max(0.0, min(1.0, float(py + dy)))
            ])
        return new_poly

    def _detect_drift(self, src_img: np.ndarray, dst_img: np.ndarray, old_box: List[float], new_box: List[float]) -> bool:
        """比对前后帧跟踪框的局部 HSV 颜色直方图，诊断是否发生漂移/遮挡/失焦"""
        try:
            sh, sw = src_img.shape[:2]
            dh, dw = dst_img.shape[:2]

            oy1, ox1, oy2, ox2 = [int(v * (sh if idx%2==0 else sw)) for idx, v in enumerate(old_box)]
            ny1, nx1, ny2, nx2 = [int(v * (dh if idx%2==0 else dw)) for idx, v in enumerate(new_box)]

            # 物理限制尺寸保护
            if (oy2 - oy1) < 4 or (ox2 - ox1) < 4 or (ny2 - ny1) < 4 or (nx2 - nx1) < 4:
                return False

            src_crop = src_img[oy1:oy2, ox1:ox2]
            dst_crop = dst_img[ny1:ny2, nx1:nx2]

            src_hsv = cv2.cvtColor(src_crop, cv2.COLOR_BGR2HSV)
            dst_hsv = cv2.cvtColor(dst_crop, cv2.COLOR_BGR2HSV)

            hist1 = cv2.calcHist([src_hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
            hist2 = cv2.calcHist([dst_hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])

            cv2.normalize(hist1, hist1, 0, 1, cv2.NORM_MINMAX)
            cv2.normalize(hist2, hist2, 0, 1, cv2.NORM_MINMAX)

            score = cv2.compareHist(hist1, hist2, cv2.HISTCMP_CORREL)
            # 优先使用配置项，退避到 consensus_iou_threshold 复合计算
            if self.config:
                drift_threshold = float(self.config.get("active_learning.drift_confidence_threshold", 0.5))
            else:
                drift_threshold = 0.5
            return score < drift_threshold
        except Exception:
            return False

    def _fallback_copy(self, annotations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [ann.copy() for ann in annotations]
