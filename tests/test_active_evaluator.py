import pytest
import math
from src.inference.active_evaluator import (
    calculate_soft_voting_entropy,
    calculate_boundary_uncertainty,
    evaluate_image_active_learning_score
)

def test_calculate_soft_voting_entropy_balanced():
    """
    测试软投票香农熵。当多个模型预测极其分歧不一致时，熵应当取得较高值。
    """
    # 模拟两个模型，分别倾向于两个不同的类别，争议极大
    probs_list = [
        [0.9, 0.1],  # 模型A非常确信是类别0
        [0.1, 0.9]   # 模型B非常确信是类别1
    ]
    # 平均类别概率为 [0.5, 0.5]，这是二分类概率分布下的最大可能香农熵
    entropy = calculate_soft_voting_entropy(probs_list)

    # 归一化后的最大香农熵应当是 1.0 (因为 math.log2(2) = 1.0)
    assert abs(entropy - 1.0) < 1e-4


def test_calculate_soft_voting_entropy_unanimous():
    """
    测试软投票香农熵。当所有模型一致同意且非常确信时，熵应当极低。
    """
    probs_list = [
        [0.99, 0.01],
        [0.98, 0.02]
    ]
    # 一致度极高，软投票熵应当接近 0
    entropy = calculate_soft_voting_entropy(probs_list)
    assert entropy < 0.15


def test_calculate_boundary_uncertainty_score():
    """
    测试目标检测边界框决策边界不确定性测度。
    """
    # 刚好等于决策边界 0.5 的框，其不确定度应该取得最大值 1.0
    u_max = calculate_boundary_uncertainty([0.5])
    assert abs(u_max - 1.0) < 1e-4

    # 远离 0.5 决策边界的框（如极其坚信 0.99），不确定度应当极低
    u_low = calculate_boundary_uncertainty([0.99])
    assert u_low < 0.01


def test_evaluate_image_active_learning_score_integration():
    """
    测试主动学习主打分评估引擎对分类和检测任务的集成能力。
    """
    # 1. 验证分类任务集成
    score_cls = evaluate_image_active_learning_score('classification', [{"confidence": 0.5}])
    # [0.5, 0.5] 的概率应该产出归一化后最大的香农熵 1.0
    assert abs(score_cls - 1.0) < 1e-4

    # 2. 验证检测任务集成
    score_det = evaluate_image_active_learning_score('detection', [
        {"annotations": [{"confidence": 0.5}]}
    ])
    assert abs(score_det - 1.0) < 1e-4
