#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
LidarProcessor (雷达三维点云预处理算子核心模块)
纯 NumPy 向量化矩阵运算实现，高性能体素下采样 (Voxel Downsampling) 与三维直通滤波 (Pass-through Filtering)。
不依赖任何重型外部 C++ 库（如 Open3D / PCL），跨平台兼容性 100% 极速工作。
"""
import numpy as np
from typing import List, Tuple, Optional, Any


class LidarProcessor:
    """
    雷达 3D 点云数据高性能过滤与压缩引擎。
    """
    
    def __init__(self, config_manager: Optional[Any] = None):
        from src.config.config_manager import ConfigManager
        self.config = config_manager if config_manager is not None else ConfigManager()

    def process(
        self,
        points: np.ndarray,
        voxel_size: Optional[float] = None,
        x_range: Optional[Tuple[float, float]] = None,
        y_range: Optional[Tuple[float, float]] = None,
        z_range: Optional[Tuple[float, float]] = None
    ) -> np.ndarray:
        """
        组合直通滤波与体素下采样的雷达点云端到端高性能处理工作流。
        所有缺省参数自适应从全局配置文件 ConfigManager 中动态拉取，杜绝任何形式的代码硬编码。
        """
        if voxel_size is None:
            voxel_size = float(self.config.get("processors.lidar.default_voxel_size", 0.05))
            
        if x_range is None:
            x_list = self.config.get("processors.lidar.default_x_range", [-4.0, 4.0])
            x_range = (float(x_list[0]), float(x_list[1]))
            
        if y_range is None:
            y_list = self.config.get("processors.lidar.default_y_range", [-4.0, 4.0])
            y_range = (float(y_list[0]), float(y_list[1]))
            
        if z_range is None:
            z_list = self.config.get("processors.lidar.default_z_range", [-2.0, 2.0])
            z_range = (float(z_list[0]), float(z_list[1]))
            
        # 先直通滤波
        filtered = self.passthrough_filter(points, x_range, y_range, z_range)
        # 再体素下采样
        downsampled = self.voxel_downsample(filtered, voxel_size)
        return downsampled

    @staticmethod
    def passthrough_filter(
        points: np.ndarray,
        x_range: Optional[Tuple[float, float]] = None,
        y_range: Optional[Tuple[float, float]] = None,
        z_range: Optional[Tuple[float, float]] = None
    ) -> np.ndarray:
        """
        三维直通滤波器 (Pass-through Filtering)
        自动裁剪过滤指定 x、y、z 直通区间之外的无用噪点与杂乱背景。
        
        Args:
            points (np.ndarray): 输入点云矩阵，Shape 应为 (N, C)，其中前三列为 x, y, z。
            x_range (Tuple[float, float]): 允许的 x 坐标直通范围 [x_min, x_max]
            y_range (Tuple[float, float]): 允许的 y 坐标直通范围 [y_min, y_max]
            z_range (Tuple[float, float]): 允许的 z 坐标直通范围 [z_min, z_max]
            
        Returns:
            np.ndarray: 直通滤波裁剪过滤后的高质量点云矩阵。
        """
        if len(points) == 0:
            return points
            
        mask = np.ones(len(points), dtype=bool)
        
        # 1. 过滤 X 轴空间
        if x_range is not None:
            mask &= (points[:, 0] >= x_range[0]) & (points[:, 0] <= x_range[1])
            
        # 2. 过滤 Y 轴空间
        if y_range is not None:
            mask &= (points[:, 1] >= y_range[0]) & (points[:, 1] <= y_range[1])
            
        # 3. 过滤 Z 轴空间
        if z_range is not None:
            mask &= (points[:, 2] >= z_range[0]) & (points[:, 2] <= z_range[1])
            
        filtered_points = points[mask]
        print(f"[LidarProcessor] Pass-through filtered: {len(points)} points -> {len(filtered_points)} points.")
        return filtered_points

    @staticmethod
    def voxel_downsample(points: np.ndarray, voxel_size: float) -> np.ndarray:
        """
        高性能体素下采样 (Voxel Downsampling) 算法。
        基于纯 NumPy 向量化矩阵分组聚合设计 (np.unique + np.add.at)。
        将海量点云压缩为每个体素网格网格质心，保持几何形貌结构的同时让前端流畅交互渲染。
        
        Args:
            points (np.ndarray): 点云矩阵，Shape 应为 (N, C)。前三列为 x, y, z。
            voxel_size (float): 体素网格边长大小（单位：米，如 0.05 代表 5cm 立方网格）。
            
        Returns:
            np.ndarray: 体素下采样后的轻量级点云矩阵。
        """
        if len(points) == 0 or voxel_size <= 0.0:
            return points
            
        # 1. 提取三维空间坐标
        xyz = points[:, :3]
        
        # 2. 计算每个点落入的体素格子网格坐标索引
        min_bound = xyz.min(axis=0)
        voxel_coords = np.floor((xyz - min_bound) / voxel_size).astype(np.int64)
        
        # 3. 极速哈希编码：将 3D 整型索引网格坐标映射为一维唯一标识哈希值
        # 乘上大素数以最大化防止桶碰撞
        hash_ids = voxel_coords[:, 0] * 73856093 ^ voxel_coords[:, 1] * 19349663 ^ voxel_coords[:, 2] * 83492791
        
        # 4. 利用 np.unique 进行分群分组，获取 inverse 映射指针和每个网格内的点数总计
        unique_hashes, idx_inverse, counts = np.unique(hash_ids, return_inverse=True, return_counts=True)
        
        # 5. 矩阵级无循环累加 (np.add.at)
        num_voxels = len(unique_hashes)
        sum_points = np.zeros((num_voxels, points.shape[1]), dtype=np.float32)
        np.add.at(sum_points, idx_inverse, points)
        
        # 6. 计算每个网格内的质心坐标，合流非空间通道（如反射强度 intensity 等字段自适应保留）
        downsampled_points = sum_points / counts[:, np.newaxis]
        
        print(f"[LidarProcessor] Voxel downsampled (Voxel Size: {voxel_size}m): {len(points)} points -> {len(downsampled_points)} points.")
        return downsampled_points
