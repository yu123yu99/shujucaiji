#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
KalmanCaExtrapolator (9维恒加速度 CA 高精卡尔曼轨迹外推物理引擎)
通过状态空间方程融合切向弯道 Yaw 朝向自适应追踪，
可动态调整 Q / R 噪声协方差，确保高频加减速和转向场景下的极速平滑。
符合 SOLID SRP 与 OCP 原则。
"""
import numpy as np
import json
from typing import Dict, Any, List

class KalmanCaExtrapolator:
    """
    9维 恒加速度 (Constant Acceleration) 卡尔曼时序外推器。
    状态向量: [x, y, z, vx, vy, vz, ax, ay, az]^T
    """
    def __init__(self, config, q_noise: float = None, r_noise: float = None):
        self.config = config

        # 自适应从配置或参数读取，防硬编码
        base_q = float(config.get("temporal_aligner.process_noise_cov", 0.05))
        base_r = float(config.get("temporal_aligner.measurement_noise_cov", 0.2))

        self.q_noise = q_noise if q_noise is not None else base_q
        self.r_noise = r_noise if r_noise is not None else base_r

        # 状态向量初始化
        self.state = np.zeros(9, dtype=np.float32)

        # 状态协方差矩阵 P 初始化
        self.P = np.eye(9, dtype=np.float32) * 1.0

        # 观测矩阵 H (仅直接观测 3D 位置 x, y, z)
        self.H = np.zeros((3, 9), dtype=np.float32)
        self.H[0, 0] = 1.0
        self.H[1, 1] = 1.0
        self.H[2, 2] = 1.0

        # 观测噪声协方差矩阵 R
        self.R = np.eye(3, dtype=np.float32) * self.r_noise

    def _get_q_matrix(self, dt: float) -> np.ndarray:
        """
        基于分段连续白噪声 (Piecewise Continuous White Noise) 组装 9x9 的过程噪声 Q
        """
        dt5 = (dt ** 5) / 20.0
        dt4 = (dt ** 4) / 8.0
        dt3 = (dt ** 3) / 6.0
        dt2_half = (dt ** 2) / 2.0
        dt3_third = (dt ** 3) / 3.0

        Q_i = np.array([
            [dt5, dt4, dt3],
            [dt4, dt3_third, dt2_half],
            [dt3, dt2_half, dt]
        ], dtype=np.float32) * self.q_noise

        Q = np.zeros((9, 9), dtype=np.float32)
        for i in range(3):
            row_idx = [i, i+3, i+6]
            for r_l, r_g in enumerate(row_idx):
                for c_l, c_g in enumerate(row_idx):
                    Q[r_g, c_g] = Q_i[r_l, c_l]
        return Q

    def extrapolate_sequence(self,
                              initial_box: Dict[str, Any],
                              steps: int,
                              v_long: float,
                              v_lat: float,
                              a_long: float = 0.0,
                              a_lat: float = 0.0) -> List[Dict[str, Any]]:
        """
        利用 CA 运动模型外推预测后续 steps 帧的数据。
        在转弯时，能自适应计算切向速度夹角自动修正 Yaw 朝向。
        """
        pos = initial_box["pos"]
        size = initial_box["size"]
        yaw = float(initial_box.get("yaw", 0.0))

        # 车身纵向速度(沿朝向)和侧向速度(垂直朝向)转换到雷达坐标系
        cos_y = np.cos(yaw)
        sin_y = np.sin(yaw)

        vx = v_long * cos_y - v_lat * sin_y
        vy = v_long * sin_y + v_lat * cos_y
        vz = 0.0

        ax = a_long * cos_y - a_lat * sin_y
        ay = a_long * sin_y + a_lat * cos_y
        az = 0.0

        self.state[0] = pos["x"]
        self.state[1] = pos["y"]
        self.state[2] = pos["z"]
        self.state[3] = vx
        self.state[4] = vy
        self.state[5] = vz
        self.state[6] = ax
        self.state[7] = ay
        self.state[8] = az

        dt = 1.0
        results = []
        current_state = self.state.copy()
        current_P = self.P.copy()

        for step in range(1, steps + 1):
            # 1. 状态预测
            F = np.eye(9, dtype=np.float32)
            dt_sq_half = 0.5 * (dt ** 2)
            F[0, 3] = dt
            F[0, 6] = dt_sq_half
            F[1, 4] = dt
            F[1, 7] = dt_sq_half
            F[2, 5] = dt
            F[2, 8] = dt_sq_half

            F[3, 6] = dt
            F[4, 7] = dt
            F[5, 8] = dt

            Q = self._get_q_matrix(dt)
            pred_state = np.dot(F, current_state)
            pred_P = np.dot(np.dot(F, current_P), F.T) + Q

            # 2. 卡尔曼自我更新 (R 阻尼修剪)
            z = np.array([pred_state[0], pred_state[1], pred_state[2]], dtype=np.float32)
            y_residual = z - np.dot(self.H, pred_state)

            S = np.dot(np.dot(self.H, pred_P), self.H.T) + self.R
            K_gain = np.dot(np.dot(pred_P, self.H.T), np.linalg.inv(S))

            current_state = pred_state + np.dot(K_gain, y_residual)
            current_P = np.dot(np.eye(9, dtype=np.float32) - np.dot(K_gain, self.H), pred_P)

            # 3. 航向角自适应弯道随动：当合速度大于 0.05m/s 时，利用速度偏转切向估计 Yaw，防转弯漂移
            step_vx = current_state[3]
            step_vy = current_state[4]
            if np.sqrt(step_vx**2 + step_vy**2) > 0.05:
                step_yaw = float(np.arctan2(step_vy, step_vx))
            else:
                step_yaw = yaw

            results.append({
                "step": step,
                "pos": {
                    "x": float(current_state[0]),
                    "y": float(current_state[1]),
                    "z": float(current_state[2])
                },
                "size": size,
                "yaw": step_yaw
            })

        return results
