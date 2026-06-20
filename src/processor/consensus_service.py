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
        threshold = float(self.config.get("annotation_quality.consensus_iou_threshold", 0.7))

        conflicts = []
        diff_matrix = []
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
                elif (ann1.get("box_pos") or ann1.get("pos")) and (ann2.get("box_pos") or ann2.get("pos")):
                    # 支持 Oriented 3D Bounding Box (3D LiDAR 点云标注框) 立体几何共识计算
                    try:
                        from src.processor.iou_3d_calculator import Iou3DCalculator
                        calc = Iou3DCalculator()
                        b1 = {
                            "pos": ann1.get("box_pos") or ann1.get("pos"),
                            "size": ann1.get("box_size") or ann1.get("size"),
                            "yaw": ann1.get("box_yaw") or ann1.get("yaw", 0.0)
                        }
                        b2 = {
                            "pos": ann2.get("box_pos") or ann2.get("pos"),
                            "size": ann2.get("box_size") or ann2.get("size"),
                            "yaw": ann2.get("box_yaw") or ann2.get("yaw", 0.0)
                        }
                        current_iou = calc.calculate_3d_iou(b1, b2)
                    except Exception as err:
                        print(f"Warning: Failed to calculate 3D IoU in consensus: {err}")
                        current_iou = 0.0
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

                status = "agreed" if best_iou >= threshold else "conflict"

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

                diff_matrix.append({
                    "v1_idx": idx1,
                    "v2_idx": best_match_idx,
                    "v1_label": label1,
                    "v2_label": label1,
                    "v1_annotation": ann1,
                    "v2_annotation": anns_v2[best_match_idx],
                    "iou": best_iou,
                    "status": status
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

                diff_matrix.append({
                    "v1_idx": idx1,
                    "v2_idx": -1,
                    "v1_label": label1,
                    "v2_label": None,
                    "v1_annotation": ann1,
                    "v2_annotation": None,
                    "iou": 0.0,
                    "status": "missing_in_v2"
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

                diff_matrix.append({
                    "v1_idx": -1,
                    "v2_idx": idx2,
                    "v1_label": None,
                    "v2_label": ann2.get("label"),
                    "v1_annotation": None,
                    "v2_annotation": ann2,
                    "iou": 0.0,
                    "status": "missing_in_v1"
                })

        mean_iou = float(np.mean(iou_scores)) if iou_scores else 1.0

        return {
            "consensus_score": mean_iou,
            "conflicts": conflicts,
            "diff_matrix": diff_matrix,
            "is_consensus": len(conflicts) == 0,
            "threshold_configured": threshold
        }

    def resolve_consensus(
        self,
        anns_v1: List[Dict[str, Any]],
        anns_v2: List[Dict[str, Any]],
        strategy: str = "average"
    ) -> List[Dict[str, Any]]:
        """
        根据指定策略合并/仲裁两组标注。
        strategy: 'use_v1', 'use_v2', 'average'
        """
        if strategy == "use_v1":
            return anns_v1
        if strategy == "use_v2":
            return anns_v2

        resolved = []
        matched_v2_indices = set()

        # 1. 贪心对齐并合并
        for ann1 in anns_v1:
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
                elif (ann1.get("box_pos") or ann1.get("pos")) and (ann2.get("box_pos") or ann2.get("pos")):
                    try:
                        from src.processor.iou_3d_calculator import Iou3DCalculator
                        calc = Iou3DCalculator()
                        b1 = {
                            "pos": ann1.get("box_pos") or ann1.get("pos"),
                            "size": ann1.get("box_size") or ann1.get("size"),
                            "yaw": ann1.get("box_yaw") or ann1.get("yaw", 0.0)
                        }
                        b2 = {
                            "pos": ann2.get("box_pos") or ann2.get("pos"),
                            "size": ann2.get("box_size") or ann2.get("size"),
                            "yaw": ann2.get("box_yaw") or ann2.get("yaw", 0.0)
                        }
                        current_iou = calc.calculate_3d_iou(b1, b2)
                    except Exception:
                        current_iou = 0.0
                else:
                    current_iou = 1.0 if ann1.get("label") == ann2.get("label") else 0.0

                if current_iou > best_iou:
                    best_iou = current_iou
                    best_match_idx = idx2

            if best_match_idx != -1 and best_iou >= 0.1:
                matched_v2_indices.add(best_match_idx)
                ann2 = anns_v2[best_match_idx]

                # 融合合并
                merged = ann1.copy()

                # 计算加权权重或纯平均权重
                conf1 = ann1.get("confidence", 1.0)
                conf2 = ann2.get("confidence", 1.0)

                if strategy == "weighted_iou":
                    # 基于 IoU 与 置信度 综合加权平均
                    total_weight = conf1 + conf2
                    if total_weight > 0.0:
                        w1 = conf1 / total_weight
                        w2 = conf2 / total_weight
                    else:
                        w1 = 0.5
                        w2 = 0.5
                else:
                    # 默认 average 算术平均
                    w1 = 0.5
                    w2 = 0.5

                # 融合 box
                if ann1.get("box") and ann2.get("box"):
                    b1, b2 = ann1["box"], ann2["box"]
                    merged["box"] = [
                        float(b1[0] * w1 + b2[0] * w2),
                        float(b1[1] * w1 + b2[1] * w2),
                        float(b1[2] * w1 + b2[2] * w2),
                        float(b1[3] * w1 + b2[3] * w2)
                    ]
                # 融合 polygon
                elif ann1.get("polygon") and ann2.get("polygon"):
                    p1, p2 = ann1["polygon"], ann2["polygon"]
                    if len(p1) == len(p2):
                        merged_poly = []
                        for pt1, pt2 in zip(p1, p2):
                            merged_poly.append([
                                float(pt1[0] * w1 + pt2[0] * w2),
                                float(pt1[1] * w1 + pt2[1] * w2)
                            ])
                        merged["polygon"] = merged_poly
                    else:
                        # 顶点数不同，保留高置信度一方的多边形
                        merged["polygon"] = p1 if conf1 >= conf2 else p2
                # 融合 3D box
                elif (ann1.get("box_pos") or ann1.get("pos")) and (ann2.get("box_pos") or ann2.get("pos")):
                    pos1 = ann1.get("box_pos") or ann1.get("pos")
                    pos2 = ann2.get("box_pos") or ann2.get("pos")
                    size1 = ann1.get("box_size") or ann1.get("size")
                    size2 = ann2.get("box_size") or ann2.get("size")
                    yaw1 = ann1.get("box_yaw") or ann1.get("yaw", 0.0)
                    yaw2 = ann2.get("box_yaw") or ann2.get("yaw", 0.0)

                    merged["box_pos"] = {
                        "x": float(pos1["x"] * w1 + pos2["x"] * w2),
                        "y": float(pos1["y"] * w1 + pos2["y"] * w2),
                        "z": float(pos1["z"] * w1 + pos2["z"] * w2)
                    }
                    merged["box_size"] = {
                        "w": float(size1["w"] * w1 + size2["w"] * w2),
                        "h": float(size1["h"] * w1 + size2["h"] * w2),
                        "d": float(size1["d"] * w1 + size2["d"] * w2)
                    }
                    merged["box_yaw"] = float(yaw1 * w1 + yaw2 * w2)

                merged["confidence"] = float(conf1 * w1 + conf2 * w2)
                resolved.append(merged)
            else:
                # v1 独有，在 'average' 或 'weighted_iou' 策略下保留 (并集)
                resolved.append(ann1)

        # 2. 把 v2 独有的未匹配项也塞入 (并集)
        for idx2, ann2 in enumerate(anns_v2):
            if idx2 not in matched_v2_indices:
                resolved.append(ann2)

        return resolved
