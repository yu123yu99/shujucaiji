import cv2
import numpy as np
from typing import List, Dict, Any, Tuple
from src.config.config_manager import ConfigManager

def calculate_bbox_iou(box1: List[float], box2: List[float]) -> float:
    """
    计算两个矩形框的交并比 (IoU)。
    矩形框格式: [ymin, xmin, ymax, xmax]
    """
    ymin1, xmin1, ymax1, xmax1 = box1
    ymin2, xmin2, ymax2, xmax2 = box2

    # 计算交集矩形的边界
    intersect_ymin = max(ymin1, ymin2)
    intersect_xmin = max(xmin1, xmin2)
    intersect_ymax = min(ymax1, ymax2)
    intersect_xmax = min(xmax1, xmax2)

    # 计算交集面积
    intersect_w = max(0.0, intersect_xmax - intersect_xmin)
    intersect_h = max(0.0, intersect_ymax - intersect_ymin)
    intersect_area = intersect_w * intersect_h

    # 计算各自矩形面积
    area1 = (xmax1 - xmin1) * (ymax1 - ymin1)
    area2 = (xmax2 - xmin2) * (ymax2 - ymin2)
    
    union_area = area1 + area2 - intersect_area
    if union_area <= 0.0:
        return 0.0
        
    return float(intersect_area / union_area)

def calculate_polygon_iou(poly1: List[List[float]], poly2: List[List[float]]) -> float:
    """
    基于 OpenCV 离屏二进制 Mask 绘制计算两个多边形的交并比 (IoU)。
    poly 格式: [[x1, y1], [x2, y2], ...] 归一化坐标。
    """
    if not poly1 or not poly2:
        return 0.0

    # 离屏画布分辨率，256x256 既能保证足够的边缘计算精度，又能保持微妙级的极速计算
    size = 256
    mask1 = np.zeros((size, size), dtype=np.uint8)
    mask2 = np.zeros((size, size), dtype=np.uint8)

    # 转换为离屏物理像素坐标
    pts1 = (np.array(poly1) * size).astype(np.int32)
    pts2 = (np.array(poly2) * size).astype(np.int32)

    # 绘制实心多边形
    cv2.fillPoly(mask1, [pts1], 255)
    cv2.fillPoly(mask2, [pts2], 255)

    # 像素级交并逻辑运算
    intersection = cv2.bitwise_and(mask1, mask2)
    union = cv2.bitwise_or(mask1, mask2)

    num_intersection = np.sum(intersection == 255)
    num_union = np.sum(union == 255)

    if num_union == 0:
        return 0.0

    return float(num_intersection / num_union)

class ConsensusEvaluator:
    """
    标注一致性共识冲突评估器。
    对同张图像的不同版本或不同标注员提交的标注数据进行 IoU 几何一致性分析。
    """
    def __init__(self, config: ConfigManager):
        self.config = config

    def evaluate_consensus(self, anns_v1: List[Dict[str, Any]], anns_v2: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        对比两组标注的相似性，并返回详尽的冲突报告。
        """
        threshold = float(self.config.get("training.consensus_iou_threshold", 0.7))
        
        conflicts = []
        matched_v2_indices = set()
        iou_scores = []
        
        # 贪心匹配算法，评估相似的同类对象
        for idx1, ann1 in enumerate(anns_v1):
            label1 = ann1.get("label")
            best_iou = -1.0
            best_match_idx = -1
            
            for idx2, ann2 in enumerate(anns_v2):
                if idx2 in matched_v2_indices:
                    continue
                if ann2.get("label") != label1:
                    continue
                    
                # 计算几何 IoU
                current_iou = 0.0
                if ann1.get("polygon") and ann2.get("polygon"):
                    current_iou = calculate_polygon_iou(ann1["polygon"], ann2["polygon"])
                elif ann1.get("box") and ann2.get("box"):
                    current_iou = calculate_bbox_iou(ann1["box"], ann2["box"])
                else:
                    # 单分类或类型不匹配
                    current_iou = 1.0 if ann1.get("label") == ann2.get("label") else 0.0
                    
                if current_iou > best_iou:
                    best_iou = current_iou
                    best_match_idx = idx2
            
            # 判定匹配情况
            if best_match_idx != -1 and best_iou >= 0.1: # 设定宽松的初步对齐阈值
                matched_v2_indices.add(best_match_idx)
                iou_scores.append(best_iou)
                
                # 如果最高匹配 IoU 低于共识门限，记录为空间位置冲突
                if best_iou < threshold:
                    conflicts.append({
                        "type": "geometry_mismatch",
                        "label": label1,
                        "v1_annotation": ann1,
                        "v2_annotation": anns_v2[best_match_idx],
                        "iou": best_iou,
                        "message": f"类别 [{label1}] 的空间 IoU 重合度仅为 {best_iou:.2f}，低于共识阈值 {threshold}"
                    })
            else:
                # V1 中有此标注，但在 V2 中完全无匹配项（V2 漏标或 V1 多标）
                conflicts.append({
                    "type": "missing_in_v2",
                    "label": label1,
                    "v1_annotation": ann1,
                    "v2_annotation": None,
                    "iou": 0.0,
                    "message": f"标注版本 1 中的目标 [{label1}] 在版本 2 中完全缺失或不对应"
                })
                
        # 扫描 V2 中未被匹配的孤儿标注项 (V1 漏标或 V2 多标)
        for idx2, ann2 in enumerate(anns_v2):
            if idx2 not in matched_v2_indices:
                conflicts.append({
                    "type": "missing_in_v1",
                    "label": ann2.get("label"),
                    "v1_annotation": None,
                    "v2_annotation": ann2,
                    "iou": 0.0,
                    "message": f"标注版本 2 中的新增目标 [{ann2.get('label')}] 在版本 1 中不存在"
                })

        mean_iou = float(np.mean(iou_scores)) if iou_scores else 1.0
        
        return {
            "consensus_score": mean_iou,
            "conflicts": conflicts,
            "is_consensus": len(conflicts) == 0,
            "threshold_configured": threshold
        }
