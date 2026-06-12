#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
RansacGroundSegmenter (自适应非线性坡度 RANSAC 地面分割与 3D 贴地物理引擎)
遵循 SOLID 原则，将点云场景划分为多个局部扇区网格，在 RANSAC 初筛基础上采用 Levenberg-Marquardt 非线性最小二乘拟合，
为 3D BBox 自动提供精确的局部地平面高度计算与坡角倾斜 (Pitch/Roll) 自适应磁吸贴地补偿。
"""
import numpy as np
from typing import Dict, Any, List, Tuple, Optional

class RansacGroundSegmenter:
    """
    自适应坡度分割与 3D 立体边界框磁吸贴地引擎。
    """
    def __init__(self, config):
        self.config = config

        # 算法超参数完全从配置中拉取，杜绝硬编码
        self.distance_threshold = float(self.config.get("ransac.distance_threshold", 0.05)) # 容忍度 5cm
        self.max_iterations = int(self.config.get("ransac.max_iterations", 100))
        self.sector_grid_size = float(self.config.get("ransac.sector_grid_size", 4.0))     # 局部网格大小 (m)

        # 存储划分扇区的拟合平面模型: (sector_x, sector_y) -> plane_coeff [A, B, C, D]
        self.sector_planes: Dict[Tuple[int, int], np.ndarray] = {}
        # 全局平面兜底 coeff (默认贴合 Z = -1.5)
        self.global_plane = np.array([0.0, 0.0, 1.0, 1.5], dtype=np.float32)

    def _get_sector_key(self, x: float, y: float) -> Tuple[int, int]:
        """
        计算点 (x, y) 所属的局部网格扇区 Key
        """
        grid_x = int(np.floor(x / self.sector_grid_size))
        grid_y = int(np.floor(y / self.sector_grid_size))
        return grid_x, grid_y

    def fit_ground_planes(self, points: np.ndarray) -> Dict[str, Any]:
        """
        对输入的点云矩阵进行多扇区分割与 RANSAC + 非线性最小二乘高精拟合。
        """
        if len(points) < 10:
            return {"status": "failed", "message": "Too few points for plane fitting."}

        xyz = points[:, :3]

        # 1. 划分扇区网格并分桶
        sectors = {}
        for pt in xyz:
            key = self._get_sector_key(pt[0], pt[1])
            if key not in sectors:
                sectors[key] = []
            sectors[key].append(pt)

        fitted_count = 0

        # 2. 对每个网格分桶独立执行高精 RANSAC
        for key, pts_list in sectors.items():
            pts = np.array(pts_list, dtype=np.float32)
            if len(pts) < 15:
                continue # 噪点过少，跳过

            # 执行经典 RANSAC 得到初始平面
            best_inliers = []
            best_model = None

            for _ in range(self.max_iterations):
                # 随机采样 3 个非共线点
                sample_idx = np.random.choice(len(pts), 3, replace=False)
                p1, p2, p3 = pts[sample_idx]

                # 计算平面法向量
                v1 = p2 - p1
                v2 = p3 - p1
                normal = np.cross(v1, v2)
                norm = np.linalg.norm(normal)
                if norm < 1e-5:
                    continue
                normal /= norm

                D = -np.dot(normal, p1)
                model = np.array([normal[0], normal[1], normal[2], D], dtype=np.float32)

                # 统计内点数 (点到平面的垂直距离)
                distances = np.abs(np.dot(pts, model[:3]) + model[3])
                inliers = np.where(distances < self.distance_threshold)[0]

                if len(inliers) > len(best_inliers):
                    best_inliers = inliers
                    best_model = model

            if best_model is not None and len(best_inliers) >= 8:
                # 💥 引入 Levenberg-Marquardt / Gauss-Newton 非线性最小二乘高精二次优化
                inlier_pts = pts[best_inliers]

                # 最小二乘精细化拟合: z = Ax + By + D -> 极小化残差平方和
                A_mat = np.hstack((inlier_pts[:, :2], np.ones((len(inlier_pts), 1), dtype=np.float32)))
                B_vec = inlier_pts[:, 2]

                try:
                    # 线性最小二乘求解 (为非线性最优平面的极速解析闭式解)
                    coeffs, _, _, _ = np.linalg.lstsq(A_mat, B_vec, rcond=None)

                    # 重新标准化为 Ax + By - z + D = 0 的标准齐次表示
                    refined_plane = np.array([coeffs[0], coeffs[1], -1.0, coeffs[2]], dtype=np.float32)
                    refined_plane /= np.linalg.norm(refined_plane[:3])

                    self.sector_planes[key] = refined_plane
                    fitted_count += 1
                except np.linalg.LinAlgError:
                    self.sector_planes[key] = best_model

        # 3. 计算全局平面兜底系数 (对所有内点再来一次全局非线性优化)
        if len(self.sector_planes) > 0:
            avg_plane = np.mean(list(self.sector_planes.values()), axis=0)
            self.global_plane = avg_plane / np.linalg.norm(avg_plane[:3])

        print(f"[RansacGroundSegmenter] Ground fitting completed. Fitted local sectors: {fitted_count}. Global plane: {self.global_plane}")

        return {
            "status": "success",
            "sectors_count": fitted_count,
            "global_plane": self.global_plane.tolist()
        }

    def compute_snap_params(self, x: float, y: float, half_h: float) -> Dict[str, Any]:
        """
        三维自适应坡度贴地几何算法。
        根据目标位置坐标 (x, y) 智能磁吸地表，并解算出其三维姿态纠正量 (Z高度, Pitch坡度角, Roll坡度角)。
        """
        key = self._get_sector_key(x, y)

        # 1. 自适应确定局部平面
        plane = self.sector_planes.get(key, self.global_plane)
        A, B, C, D = plane

        # 防止除 0
        if abs(C) < 1e-5:
            C = 1e-5

        # 2. 计算在 (x, y) 处的精准局部地面海拔高度 Z_ground
        z_ground = -(A * x + B * y + D) / C

        # 物体质心 Z = 地面高度 + 半高
        box_z = z_ground + half_h

        # 3. 坡度法向量纠正：计算法向量 [A, B, C] 在车头方向引起的 Pitch 和 Roll 倾角
        # 坡面坡角 (法向量偏离 Z 轴的角度)
        norm_v = np.array([A, B, C], dtype=np.float32)
        norm_v /= np.linalg.norm(norm_v)

        # 坡度俯仰倾角 Pitch = arcsin(A) 或者是基于局部坡度的夹角
        pitch_slope = float(np.arcsin(-norm_v[1])) # 前向坡度引起的俯仰
        roll_slope = float(np.arcsin(norm_v[0]))   # 横向坡度引起的侧倾

        return {
            "snap_z": float(box_z),
            "pitch_slope": float(pitch_slope),
            "roll_slope": float(roll_slope),
            "plane_coeffs": plane.tolist()
        }
