import math
from typing import List, Dict, Any

def calculate_soft_voting_entropy(probs_list: List[List[float]]) -> float:
    """
    计算分类任务中多模型预测概率的软投票香农熵 (Soft-Voting Shannon Entropy)。
    probs_list: 各个模型对各个类别的置信度概率列表，例如 [[0.8, 0.2], [0.3, 0.7]]
    """
    if not probs_list:
        return 0.0

    num_models = len(probs_list)
    num_classes = len(probs_list[0])

    # 1. 求解所有模型的平均类别概率分布 P
    avg_probs = [0.0] * num_classes
    for probs in probs_list:
        # 对齐概率维度防止越界
        for c in range(min(num_classes, len(probs))):
            avg_probs[c] += probs[c]

    # 归一化均值
    for c in range(num_classes):
        avg_probs[c] /= num_models

    # 重构概率和为 1.0 (防止由于浮点精度产生微弱漂移)
    prob_sum = sum(avg_probs)
    if prob_sum > 0:
        avg_probs = [p / prob_sum for p in avg_probs]
    else:
        avg_probs = [1.0 / num_classes] * num_classes

    # 2. 求解香农熵 H = -sum(p_i * log2(p_i))
    entropy = 0.0
    for p in avg_probs:
        if p > 1e-9:
            entropy -= p * math.log2(p)

    # 3. 将熵归一化到 [0, 1] 之间 (最大可能熵为 log2(num_classes))
    max_entropy = math.log2(max(2, num_classes))
    normalized_entropy = entropy / max_entropy
    return normalized_entropy


def calculate_boundary_uncertainty(confidences: List[float]) -> float:
    """
    针对目标检测，求解边界框最逼近 0.5 决策边界的置信度，
    并使用高斯钟形曲线（中心 0.5，标准差 0.15）将其投射为不确定性评分（在 0.5 取得最大值 1.0）。
    """
    if not confidences:
        return 0.0

    # 寻找最接近 0.5 决策边界的置信度值
    closest_conf = min(confidences, key=lambda c: abs(c - 0.5))

    # 高斯决策边界投射
    uncertainty = math.exp(-((closest_conf - 0.5) ** 2) / (2 * 0.15 ** 2))
    return uncertainty


def evaluate_image_active_learning_score(task_type: str, predictions_list: List[Dict[str, Any]]) -> float:
    """
    智能主动学习评估主引擎。
    综合多模型/多版本预标注置信度概率分布，融合软投票香农熵与检测边界置信度，
    为原始图片打出高精密的主动学习价值推荐评分。
    """
    if not predictions_list:
        return 0.0

    if task_type == 'classification':
        # 收集所有的类别置信度数组。若模型只返回了 top1 标签和置信度，
        # 我们仿真两类概率分布：[conf, 1 - conf]
        probs_list = []
        for pred in predictions_list:
            conf = pred.get("confidence", 0.0)
            probs_list.append([conf, max(0.0, 1.0 - conf)])

        return calculate_soft_voting_entropy(probs_list)

    elif task_type == 'detection':
        # 收集所有检测框的置信度
        confs = []
        for pred in predictions_list:
            # 兼容单模型返回的列表，或多模型汇总列表
            if "confidence" in pred:
                confs.append(pred["confidence"])
            elif "annotations" in pred:
                for ann in pred["annotations"]:
                    if "confidence" in ann:
                        confs.append(ann["confidence"])

        if not confs:
            return 0.0

        return calculate_boundary_uncertainty(confs)

    return 0.0
