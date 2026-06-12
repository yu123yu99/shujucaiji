#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Iou3DCalculator (三维空间高精立体 Oriented Bounding Box IoU 计算器)
遵循 SOLID 原则，封装 OBB 3D 相交体积与 3D IoU 计算。
支持任意偏航角 yaw 的旋转立体框的高精度交集面积多边形裁剪运算。
"""
import numpy as np
from typing import Dict, Any, List

class Iou3DCalculator:
    """
    Oriented Bounding Box (OBB) 三维立体框高精交并比计算引擎。
    采用 Sutherland-Hodgman 多边形裁剪算法精确计算两个旋转矩形在水平面上的交集面积。
    """

    @staticmethod
    def get_rotated_vertices(x: float, y: float, w: float, d: float, yaw: float) -> np.ndarray:
        """
        获取旋转矩形在 X-Y 平面上的四个顶点坐标 (按逆时针排列)
        """
        # 未旋转的相对坐标 (以 w 为 x 宽度，d 为 y 深度/长度)
        dx = w / 2.0
        dy = d / 2.0
        local_pts = np.array([
            [-dx, -dy],
            [dx, -dy],
            [dx, dy],
            [-dx, dy]
        ], dtype=np.float32)

        # 旋转矩阵 R
        cos_y = np.cos(yaw)
        sin_y = np.sin(yaw)
        R = np.array([
            [cos_y, -sin_y],
            [sin_y, cos_y]
        ], dtype=np.float32)

        # 旋转并平移顶点
        rotated_pts = np.dot(local_pts, R.T)
        rotated_pts[:, 0] += x
        rotated_pts[:, 1] += y

        return rotated_pts

    @staticmethod
    def _polygon_area(poly: np.ndarray) -> float:
        """
        计算任意多边形的面积 (鞋带公式 Shoelace Formula)
        """
        if len(poly) < 3:
            return 0.0
        x = poly[:, 0]
        y = poly[:, 1]
        return 0.5 * np.abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))

    @staticmethod
    def _intersection_points(pts1: np.ndarray, pts2: np.ndarray) -> np.ndarray:
        """
        使用 Sutherland-Hodgman 算法求两个凸多边形的交集顶点
        """
        def line_intersection(p1, p2, p3, p4):
            # 四点确定两直线的交点
            denom = (p1[0] - p2[0]) * (p3[1] - p4[1]) - (p1[1] - p2[1]) * (p3[0] - p4[0])
            if abs(denom) < 1e-6:
                return None
            num_x = (p1[0]*p2[1] - p1[1]*p2[0])*(p3[0] - p4[0]) - (p1[0] - p2[0])*(p3[0]*p4[1] - p3[1]*p4[0])
            num_y = (p1[0]*p2[1] - p1[1]*p2[0])*(p3[1] - p4[1]) - (p1[1] - p2[1])*(p3[0]*p4[1] - p3[1]*p4[0])
            return np.array([num_x / denom, num_y / denom], dtype=np.float32)

        def is_inside(p, cp1, cp2):
            # 判断点 p 是否在有向向量 cp1 -> cp2 的左侧/内侧
            return (cp2[0] - cp1[0]) * (p[1] - cp1[1]) - (cp2[1] - cp1[1]) * (p[0] - cp1[0]) >= -1e-6

        output_list = list(pts1)

        for i in range(len(pts2)):
            cp1 = pts2[i]
            cp2 = pts2[(i + 1) % len(pts2)]

            input_list = output_list
            output_list = []
            if not input_list:
                break

            s = input_list[-1]
            for p in input_list:
                if is_inside(p, cp1, cp2):
                    if not is_inside(s, cp1, cp2):
                        inter = line_intersection(s, p, cp1, cp2)
                        if inter is not None:
                            output_list.append(inter)
                    output_list.append(p)
                elif is_inside(s, cp1, cp2):
                    inter = line_intersection(s, p, cp1, cp2)
                    if inter is not None:
                        output_list.append(inter)
                s = p

        return np.array(output_list, dtype=np.float32) if output_list else np.empty((0, 2), dtype=np.float32)

    def calculate_2d_intersection_area(self, box1: Dict[str, Any], box2: Dict[str, Any]) -> float:
        """
        计算两个 Oriented Bounding Box 在水平面 (X-Y) 的精确交集面积
        """
        pos1, size1, yaw1 = box1["pos"], box1["size"], float(box1.get("yaw", 0.0))
        pos2, size2, yaw2 = box2["pos"], box2["size"], float(box2.get("yaw", 0.0))

        pts1 = self.get_rotated_vertices(pos1["x"], pos1["y"], size1["w"], size1["d"], yaw1)
        pts2 = self.get_rotated_vertices(pos2["x"], pos2["y"], size2["w"], size2["d"], yaw2)

        inter_poly = self._intersection_points(pts1, pts2)
        return self._polygon_area(inter_poly)

    def calculate_3d_iou(self, box1: Dict[str, Any], box2: Dict[str, Any]) -> float:
        """
        计算两个 Oriented Bounding Box 的立体三维 IoU 3D。

        box 格式:
        {
            "pos": {"x": float, "y": float, "z": float},
            "size": {"w": float, "h": float, "d": float},
            "yaw": float
        }
        """
        pos1, size1 = box1["pos"], box1["size"]
        pos2, size2 = box2["pos"], box2["size"]

        # 1. 计算垂直轴 Z 的相交高度
        z1_min = pos1["z"] - size1["h"] / 2.0
        z1_max = pos1["z"] + size1["h"] / 2.0
        z2_min = pos2["z"] - size2["h"] / 2.0
        z2_max = pos2["z"] + size2["h"] / 2.0

        overlap_z_min = max(z1_min, z2_min)
        overlap_z_max = min(z1_max, z2_max)
        overlap_h = max(0.0, overlap_z_max - overlap_z_min)

        if overlap_h <= 0.0:
            return 0.0

        # 2. 计算水平面的相交面积 (精确 Oriented 2D 交集)
        overlap_area = self.calculate_2d_intersection_area(box1, box2)

        if overlap_area <= 0.0:
            return 0.0

        # 3. 计算 3D 交集体积
        vol_intersection = overlap_area * overlap_h

        # 4. 计算并集体积
        vol1 = size1["w"] * size1["h"] * size1["d"]
        vol2 = size2["w"] * size2["h"] * size2["d"]
        vol_union = vol1 + vol2 - vol_intersection

        if vol_union <= 0.0:
            return 0.0

        # 5. 返回 3D IoU
        return float(vol_intersection / vol_union)
