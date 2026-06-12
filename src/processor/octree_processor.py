#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
OctreeProcessor (级联八叉树空间点云高性能流式切片处理器)
基于纯 NumPy 向量化矩阵广播加速计算的八叉树算法。
将大盘激光点云进行高精体素级空间切割，为大场景点云提供秒级按需流式加载支持。
"""
import numpy as np
from typing import Dict, Any, List, Optional, Tuple
from src.config.config_manager import ConfigManager
from src.runtime.dependencies import get_runtime_config

class OctreeNode:
    """
    八叉树空间节点。
    """
    def __init__(self, bounds: np.ndarray, depth: int = 0, node_id: str = "root"):
        # bounds: [[x_min, y_min, z_min], [x_max, y_max, z_max]]
        self.bounds = bounds
        self.depth = depth
        self.node_id = node_id
        self.points_indices = []
        self.children = [] # List[OctreeNode]
        self.is_leaf = True

class OctreeProcessor:
    """
    级联八叉树空间流式分割引擎。
    """
    def __init__(self, config_manager: Optional[ConfigManager] = None):
        self.config = config_manager if config_manager is not None else get_runtime_config()
        self.max_depth = int(self.config.get("processors.octree.max_depth", 5))
        self.min_points = int(self.config.get("processors.octree.min_points_limit", 1000))

    def build_tree(self, points: np.ndarray) -> OctreeNode:
        """
        根据输入的 (N, 4) 物理点云构建完整的八叉树。
        """
        if len(points) == 0:
            default_bounds = np.array([[-10.0, -10.0, -5.0], [10.0, 10.0, 5.0]], dtype=np.float32)
            return OctreeNode(default_bounds)

        # 1. 计算三维边界盒
        xyz = points[:, :3]
        min_bound = xyz.min(axis=0)
        max_bound = xyz.max(axis=0)

        # 扩展少许边界以防数值溢出边界点被剔除
        min_bound -= 0.01
        max_bound += 0.01

        bounds = np.array([min_bound, max_bound], dtype=np.float32)
        root = OctreeNode(bounds, depth=0, node_id="0")
        root.points_indices = np.arange(len(points))

        # 2. 递归分割
        self._split_node(root, xyz)
        return root

    def _split_node(self, node: OctreeNode, xyz: np.ndarray) -> None:
        """递归平分节点"""
        if node.depth >= self.max_depth or len(node.points_indices) <= self.min_points:
            return

        node.is_leaf = False
        min_b = node.bounds[0]
        max_b = node.bounds[1]
        center = (min_b + max_b) / 2.0

        # 计算 8 个子象限的物理包围盒
        # 顺序: 000, 001, 010, 011, 100, 101, 110, 111 (以二进制标志方向)
        sub_bounds = []
        for i in range(8):
            sub_min = np.zeros(3, dtype=np.float32)
            sub_max = np.zeros(3, dtype=np.float32)
            for d in range(3):
                if (i >> d) & 1:
                    sub_min[d] = center[d]
                    sub_max[d] = max_b[d]
                else:
                    sub_min[d] = min_b[d]
                    sub_max[d] = center[d]
            sub_bounds.append(np.array([sub_min, sub_max], dtype=np.float32))

        # 分流点到 8 个子象限
        node_pts = xyz[node.points_indices]

        for idx in range(8):
            sb = sub_bounds[idx]
            # 向量化广播匹配：判定点是否落入此象限
            mask = np.all((node_pts >= sb[0]) & (node_pts <= sb[1]), axis=1)
            child_indices = node.points_indices[mask]

            if len(child_indices) > 0:
                child = OctreeNode(sb, depth=node.depth + 1, node_id=f"{node.node_id}_{idx}")
                child.points_indices = child_indices
                node.children.append(child)
                # 递归分割
                self._split_node(child, xyz)

        # 释放中间结点的内存索引引用，保持极小内存开销
        node.points_indices = []

    def get_visible_points(self, root: OctreeNode, points: np.ndarray, frustum_min: np.ndarray, frustum_max: np.ndarray) -> np.ndarray:
        """
        利用视锥包围盒裁剪算法，高性能拉取在视口相交区域内的粒子集合。
        """
        visible_indices = []

        def traverse(node: OctreeNode):
            # 1. 快速排他裁剪：如果节点与视口包围盒完全不重合，直接剪枝剪枝！
            if np.any(node.bounds[0] > frustum_max) or np.any(node.bounds[1] < frustum_min):
                return

            # 2. 如果是叶子节点，加入点云索引
            if node.is_leaf:
                if len(node.points_indices) > 0:
                    visible_indices.extend(node.points_indices)
                return

            # 3. 否则递归遍历子节点
            for child in node.children:
                traverse(child)

        traverse(root)
        if len(visible_indices) == 0:
            return np.zeros((0, 4), dtype=np.float32)

        return points[np.array(visible_indices, dtype=np.int64)]
