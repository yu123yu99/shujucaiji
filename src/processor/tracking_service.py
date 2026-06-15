import os
import cv2
from typing import List, Dict, Any

class VideoFrameTrackerService:
    """
    视频帧跨帧标注追踪传播服务。
    使用 OpenCV Tracker (默认 KCF) 实现 2D 目标检测框的高精准时序传播。
    若 OpenCV Tracker 模块缺失或发生异常，将自动优雅降级为直接复制/平移传播，保障高可用不崩溃。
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
                    
                    # 对多边形顶点进行同等的 delta 偏移平移
                    if polygon:
                        dx = t_xmin - xmin_norm
                        dy = t_ymin - ymin_norm
                        new_poly = []
                        for pt in polygon:
                            new_poly.append([max(0.0, min(1.0, pt[0] + dx)), max(0.0, min(1.0, pt[1] + dy))])
                        new_ann["polygon"] = new_poly
                        
                    tracked_results.append(new_ann)
                else:
                    # 追踪更新失败，优雅原地复制
                    tracked_results.append(ann.copy())
            except Exception as e:
                # 异常自愈，降级复制
                print(f"[Tracker Warning] Propagation error: {e}. Falling back to copy.")
                tracked_results.append(ann.copy())
                
        return tracked_results

    def _fallback_copy(self, annotations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [ann.copy() for ann in annotations]
