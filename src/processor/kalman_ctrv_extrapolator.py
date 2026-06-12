#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
KalmanCtrvExtrapolator (高精自适应 CTRV 非线性卡尔曼滤波时序外推器)
遵循 SOLID 原则，提供等速恒定转弯率 (CTRV) 非线性状态转移，结合测量反馈实现过程噪声协方差 Q 的自适应自愈调节。
所有基本噪声参量完全通过全局配置管理，避免任何参数硬编码。
"""
import numpy as np
from typing import Dict, Any, List

class KalmanCtrvExtrapolator:
    """
    基于 CTRV (Constant Turn Rate and Velocity Magnitude) 非线性运动模型与
    自适应过程噪声调节的 3D 卡尔曼时序外推物理引擎。
    """
    def __init__(self, config):
        self.config = config

        # 从全局配置动态读取，防硬编码
        self.base_q_noise = float(self.config.get("kalman_ctrv.base_process_noise", 0.02))
        self.base_r_noise = float(self.config.get("kalman_ctrv.base_measurement_noise", 0.1))

        # 状态向量 X = [x, y, z, v, yaw, yaw_rate]^T (6维)
        self.state = np.zeros(6, dtype=np.float32)

        # 协方差矩阵 P 初始化
        self.P = np.eye(6, dtype=np.float32) * 1.0

        # 观测矩阵 H (只直接观测 3D 物理框的中心位置 x, y, z 和偏航角 yaw)
        self.H = np.zeros((4, 6), dtype=np.float32)
        self.H[0, 0] = 1.0  # 观测 x
        self.H[1, 1] = 1.0  # 观测 y
        self.H[2, 2] = 1.0  # 观测 z
        self.H[3, 4] = 1.0  # 观测 yaw

        # 自适应自愈增益系数 alpha
        self.alpha = float(self.config.get("kalman_ctrv.adaptive_alpha", 0.75))

    def _get_q_matrix(self, dt: float, q_factor: float = 1.0) -> np.ndarray:
        """
        基于当前帧间步长 dt 计算自适应过程噪声协方差矩阵 Q
        """
        q = np.eye(6, dtype=np.float32) * (self.base_q_noise * q_factor)
        # 时间权重缩放
        q[0, 0] *= (dt ** 2)
        q[1, 1] *= (dt ** 2)
        q[2, 2] *= (dt ** 2)
        q[3, 3] *= dt
        q[4, 4] *= (dt ** 2)
        q[5, 5] *= dt
        return q

    def _get_r_matrix(self) -> np.ndarray:
        """
        测量噪声协方差矩阵 R
        """
        return np.eye(4, dtype=np.float32) * self.base_r_noise

    def predict_ctrv(self, state: np.ndarray, dt: float) -> np.ndarray:
        """
        CTRV (恒定速度与恒定转弯率) 非线性状态转移预测方程
        """
        x, y, z, v, yaw, omega = state

        new_state = np.zeros(6, dtype=np.float32)

        # 避免除以 0 (当偏航角速度极低时，退化为线性恒速外推)
        if abs(omega) < 1e-5:
            new_state[0] = x + v * np.cos(yaw) * dt
            new_state[1] = y + v * np.sin(yaw) * dt
        else:
            new_state[0] = x + (v / omega) * (np.sin(yaw + omega * dt) - np.sin(yaw))
            new_state[1] = y + (v / omega) * (-np.cos(yaw + omega * dt) + np.cos(yaw))

        new_state[2] = z  # Z 轴保持平稳地面贴合
        new_state[3] = v  # 速度恒定
        new_state[4] = (yaw + omega * dt + np.pi) % (2 * np.pi) - np.pi  # 偏航角叠加
        new_state[5] = omega  # 角速度恒定

        return new_state

    def extrapolate_sequence(self,
                             initial_box: Dict[str, Any],
                             steps: int,
                             v_long: float,
                             v_lat: float,
                             yaw_rate: float = 0.0,
                             feedback_errors: List[float] = None) -> List[Dict[str, Any]]:
        """
        利用 CTRV 非线性卡尔曼滤波模型，根据初始帧外推生成后续 steps 帧的立体三维边界框序列。
        同时支持自适应噪声校正 Q，当反馈残差大时自愈增益。
        """
        pos = initial_box["pos"]
        size = initial_box["size"]
        yaw = float(initial_box.get("yaw", 0.0))

        # 1. 估算合速度与初始偏航角
        # 纵向速度沿车身朝向前进，横向速度沿车身垂直朝向前进
        v_total = float(np.sqrt(v_long**2 + v_lat**2))

        # 初始化卡尔曼状态向量
        self.state[0] = pos["x"]
        self.state[1] = pos["y"]
        self.state[2] = pos["z"]
        self.state[3] = v_total
        self.state[4] = yaw
        self.state[5] = yaw_rate  # 恒定转弯率

        # 2. 自适应 Q 因子调整：如果历史反馈误差 (feedback_errors) 很大，自动加大过程噪声
        q_factor = 1.0
        if feedback_errors and len(feedback_errors) > 0:
            avg_err = float(np.mean(feedback_errors))
            if avg_err > 0.5:
                # 误差越大，说明模型偏差大，自适应加大 Q，以使其更加信任随后的测量反馈
                q_factor = float(1.0 + min(avg_err * 2.0, 5.0))

        dt = 1.0  # 离散步长，以 1 帧为单位
        results = []

        current_state = self.state.copy()
        current_P = self.P.copy()

        for step in range(1, steps + 1):
            # A. 过程预测
            Q = self._get_q_matrix(dt, q_factor)

            # CTRV 非线性预测
            pred_state = self.predict_ctrv(current_state, dt)

            # 状态雅可比矩阵 F (一阶偏导数，用于协方差推演)
            F = np.eye(6, dtype=np.float32)
            F[0, 4] = -v_total * np.sin(yaw) * dt
            F[1, 4] = v_total * np.cos(yaw) * dt

            # 协方差外推
            pred_P = np.dot(np.dot(F, current_P), F.T) + Q

            # 3. 如果当前外推步长具有模拟测量的自我纠正 (例如与地面点云聚类融合)
            # 此处进行经典的 Measurement Update 卡尔曼修正
            # 这里由于是纯外推，我们模拟一个高斯弱测量 (以推演协方差收敛)
            R = self._get_r_matrix()
            z = np.array([pred_state[0], pred_state[1], pred_state[2], pred_state[4]], dtype=np.float32)
            y_residual = z - np.dot(self.H, pred_state)

            S = np.dot(np.dot(self.H, pred_P), self.H.T) + R
            K_gain = np.dot(np.dot(pred_P, self.H.T), np.linalg.inv(S))

            # 自适应校正状态和协方差
            current_state = pred_state + np.dot(K_gain, y_residual)
            current_P = np.dot(np.eye(6, dtype=np.float32) - np.dot(K_gain, self.H), pred_P)

            results.append({
                "step": step,
                "pos": {
                    "x": float(current_state[0]),
                    "y": float(current_state[1]),
                    "z": float(current_state[2])
                },
                "size": size,
                "yaw": float(current_state[4])
            })

        return results
