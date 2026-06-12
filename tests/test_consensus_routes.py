#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Unit Tests for Lidar Annotation Consensus API Routes
"""
import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

def test_lidar_consensus_evaluation_route():
    """
    测试 /api/lidar/consensus/evaluate 冲突评估路由
    """
    # 模拟两组在空间上稍有偏差的 3D 边界框标注数据
    anns_v1 = [
        {
            "label": "car",
            "box_pos": {"x": 1.0, "y": 2.0, "z": -0.5},
            "box_size": {"w": 1.5, "h": 2.2, "d": 1.4},
            "box_yaw": 0.1,
            "confidence": 0.90
        }
    ]
    anns_v2 = [
        {
            "label": "car",
            "box_pos": {"x": 1.4, "y": 2.1, "z": -0.5},
            "box_size": {"w": 1.55, "h": 2.1, "d": 1.42},
            "box_yaw": 0.08,
            "confidence": 0.85
        }
    ]

    response = client.post(
        "/api/lidar/consensus/evaluate",
        json={"anns_v1": anns_v1, "anns_v2": anns_v2}
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "report" in data
    # 鉴于其稍有偏差，应该返回 consensus_score，以及冲突/协商矩阵
    assert "consensus_score" in data["report"]
    assert "diff_matrix" in data["report"]

def test_lidar_consensus_resolution_route():
    """
    测试 /api/lidar/consensus/resolve 共识合并与冲突仲裁合并路由
    """
    anns_v1 = [
        {
            "label": "car",
            "box_pos": {"x": 1.0, "y": 2.0, "z": -0.5},
            "box_size": {"w": 1.5, "h": 2.2, "d": 1.4},
            "box_yaw": 0.1,
            "confidence": 0.90
        }
    ]
    anns_v2 = [
        {
            "label": "car",
            "box_pos": {"x": 2.0, "y": 2.0, "z": -0.5},
            "box_size": {"w": 1.6, "h": 2.2, "d": 1.4},
            "box_yaw": 0.2,
            "confidence": 0.80
        }
    ]

    # 采用算术平均合并策略
    response = client.post(
        "/api/lidar/consensus/resolve",
        json={"anns_v1": anns_v1, "anns_v2": anns_v2, "strategy": "average"}
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    resolved_anns = data["resolved_annotations"]

    # 检验合并后的均值共识框
    # 预期 x = (1.0 + 2.0)/2 = 1.5
    # 预期 yaw = (0.1 + 0.2)/2 = 0.15
    assert len(resolved_anns) == 1
    box = resolved_anns[0]
    assert abs(box["box_pos"]["x"] - 1.5) < 1e-4
    assert abs(box["box_yaw"] - 0.15) < 1e-4
