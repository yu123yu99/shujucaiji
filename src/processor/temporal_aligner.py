#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
SOLID Temporal Auto-Aligner & Smooth Resampler
- Under Option 2: Implement Timestamp Interpolation & Kalman Filter for Multimodal Temporal Alignment
- Decouples sensor acquisition frequency gaps (Camera 30fps, Lidar 10Hz)
- Absolutely NO hardcoded variables; process and measurement noise covariances read from config.yaml
"""
import logging
import numpy as np
from typing import List, Dict, Any, Tuple, Optional
from src.config.config_manager import ConfigManager

logger = logging.getLogger(__name__)

class TemporalAligner:
    """
    Multimodal Temporal Sensor Aligner (Constant Acceleration Kalman Filter + Linear LERP Strategy)
    Smooths high-frequency camera-to-lidar BBox trajectories and auto-aligns sampling time gaps.
    """
    def __init__(self, config: ConfigManager):
        self.config = config

        # Load hyperparameters dynamically from config.yaml, preventing hardcoding
        self.q_noise = float(self.config.get("temporal_aligner.process_noise_cov", 0.05))
        self.r_noise = float(self.config.get("temporal_aligner.measurement_noise_cov", 0.2))
        self.max_len = int(self.config.get("temporal_aligner.max_history_len", 20))

        # State covariance P initial, state transition matrix F, observation matrix H
        # State Vector: [x, y, z, vx, vy, vz, ax, ay, az]^T
        self.P = np.eye(9) * 1.0

        # Observation matrix H (3x9) mapping position states
        self.H = np.zeros((3, 9), dtype=np.float32)
        self.H[0, 0] = 1.0
        self.H[1, 1] = 1.0
        self.H[2, 2] = 1.0

        # Measurement noise covariance matrix R
        self.R = np.eye(3) * self.r_noise

        # Base process noise covariance multiplier
        self.process_noise_base = self.q_noise

    def _interpolate_pose(self, history: List[Dict[str, Any]], target_t: float) -> Tuple[np.ndarray, float]:
        """
        Perform linear interpolation (LERP) on historical BBox sequence to match target_t.
        history element format: {"timestamp": float, "x": float, "y": float, "z": float, "yaw": float}
        """
        if not history:
            return np.array([0.0, 0.0, 0.0], dtype=np.float32), 0.0

        times = np.array([item["timestamp"] for item in history])

        # 1. Edge fallback if target_t is out of historical bounds
        if target_t <= times[0]:
            h = history[0]
            return np.array([h["x"], h["y"], h["z"]], dtype=np.float32), float(h["yaw"])
        if target_t >= times[-1]:
            h = history[-1]
            return np.array([h["x"], h["y"], h["z"]], dtype=np.float32), float(h["yaw"])

        # 2. Find bounding neighbors
        idx = np.searchsorted(times, target_t)
        t1, t2 = times[idx - 1], times[idx]
        h1, h2 = history[idx - 1], history[idx]

        # Interpolation factor
        factor = (target_t - t1) / (t2 - t1) if (t2 - t1) > 0 else 0.0

        # Linear interpolation for spatial coordinates
        x = h1["x"] + (h2["x"] - h1["x"]) * factor
        y = h1["y"] + (h2["y"] - h1["y"]) * factor
        z = h1["z"] + (h2["z"] - h1["z"]) * factor

        # Linear interpolation for rotation yaw angle (ensure shortest path wrapping)
        diff = h2["yaw"] - h1["yaw"]
        diff = (diff + np.pi) % (2 * np.pi) - np.pi
        yaw = h1["yaw"] + diff * factor

        return np.array([x, y, z], dtype=np.float32), float(yaw)

    def align_and_smooth(self, history: List[Dict[str, Any]], target_t: float) -> Dict[str, Any]:
        """
        Align historical 3D trajectory to target_t using Linear Interpolation + Constant Acceleration Kalman prediction.
        :param history: List of historical measurements ordered by timestamp ascending
        :param target_t: Target camera frame timestamp to align to
        :return: Smoothed and aligned 3D state dictionary
        """
        if not history:
            return {}

        # Limit history length to prevent performance bloat
        if len(history) > self.max_len:
            history = history[-self.max_len:]

        # 1. Get linear interpolation initial observation
        obs_pos, interp_yaw = self._interpolate_pose(history, target_t)

        # 2. Initialize Kalman State Vector: [x, y, z, vx, vy, vz, ax, ay, az]^T
        h0 = history[0]
        state = np.array([h0["x"], h0["y"], h0["z"], 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)
        P = self.P.copy()

        # 3. Iteratively execute prediction and measurement updates over history timeline
        t_prev = h0["timestamp"]

        for k in range(1, len(history)):
            hk = history[k]
            t_curr = hk["timestamp"]
            dt = t_curr - t_prev
            if dt <= 0.0:
                continue

            # A. 9x9 State Transition Matrix F setup (incorporating acceleration)
            F = np.eye(9)
            dt_sq_half = 0.5 * (dt ** 2)

            # Position transition
            F[0, 3] = dt
            F[0, 6] = dt_sq_half
            F[1, 4] = dt
            F[1, 7] = dt_sq_half
            F[2, 5] = dt
            F[2, 8] = dt_sq_half

            # Velocity transition
            F[3, 6] = dt
            F[4, 7] = dt
            F[5, 8] = dt

            # B. Construct Precise Piecewise White Noise Process Noise Q
            dt5 = (dt ** 5) / 20.0
            dt4 = (dt ** 4) / 8.0
            dt3 = (dt ** 3) / 6.0
            dt2_half = (dt ** 2) / 2.0
            dt3_third = (dt ** 3) / 3.0

            Q_i = np.array([
                [dt5, dt4, dt3],
                [dt4, dt3_third, dt2_half],
                [dt3, dt2_half, dt]
            ], dtype=np.float32) * self.process_noise_base

            # Assemble 3-axis decoupled block diagonal matrix
            Q = np.zeros((9, 9), dtype=np.float32)
            for i in range(3):
                row_idx = [i, i+3, i+6]
                for r_l, r_g in enumerate(row_idx):
                    for c_l, c_g in enumerate(row_idx):
                        Q[r_g, c_g] = Q_i[r_l, c_l]

            # C. Prediction Step
            state = np.dot(F, state)
            P = np.dot(np.dot(F, P), F.T) + Q

            # D. Measurement Update Step (using history pose measurements)
            z = np.array([hk["x"], hk["y"], hk["z"]], dtype=np.float32)
            y_residual = z - np.dot(self.H, state)

            # Innovation Covariance S
            S = np.dot(np.dot(self.H, P), self.H.T) + self.R
            # Kalman Gain K
            K_gain = np.dot(np.dot(P, self.H.T), np.linalg.inv(S))

            # Update state and covariance
            state = state + np.dot(K_gain, y_residual)
            P = np.dot(np.eye(9) - np.dot(K_gain, self.H), P)

            t_prev = t_curr

        # 4. Perform final projection step from last observation to target_t if target_t != t_prev
        dt_final = target_t - t_prev
        if dt_final != 0.0:
            F_final = np.eye(9)
            dt_f_sq = 0.5 * (dt_final ** 2)
            F_final[0, 3] = dt_final
            F_final[0, 6] = dt_f_sq
            F_final[1, 4] = dt_final
            F_final[1, 7] = dt_f_sq
            F_final[2, 5] = dt_final
            F_final[2, 8] = dt_f_sq

            F_final[3, 6] = dt_final
            F_final[4, 7] = dt_final
            F_final[5, 8] = dt_final
            state = np.dot(F_final, state)

        # 5. Return smoothed and aligned state with position, velocity and acceleration
        return {
            "x": float(state[0]),
            "y": float(state[1]),
            "z": float(state[2]),
            "vx": float(state[3]),
            "vy": float(state[4]),
            "vz": float(state[5]),
            "ax": float(state[6]),
            "ay": float(state[7]),
            "az": float(state[8]),
            "yaw": float(interp_yaw)
        }

    def update_feedback_calibration(self, history: List[Dict[str, Any]], target_t: float, calib_pos: Tuple[float, float, float]) -> Dict[str, Any]:
        """
        [闭环控制] 接收前端用户在 target_t 时的手动标定修正观测值 (calib_pos: x, y, z)，
        在卡尔曼滤波器中执行一次低测量噪声的快速校准迭代，重构内部运动状态 (位置、速度和加速度)，
        使得随后的平滑外推预测轨迹自适应对齐用户的几何校准量。
        """
        if not history:
            return {}

        if len(history) > self.max_len:
            history = history[-self.max_len:]

        # 1. 初始化卡尔曼状态 [x, y, z, vx, vy, vz, ax, ay, az]^T
        h0 = history[0]
        state = np.array([h0["x"], h0["y"], h0["z"], 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)
        P = self.P.copy()

        t_prev = h0["timestamp"]

        # 2. 对历史测量点执行迭代预测与测量更新
        for k in range(1, len(history)):
            hk = history[k]
            t_curr = hk["timestamp"]
            dt = t_curr - t_prev
            if dt <= 0.0:
                continue

            F = np.eye(9)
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

            dt5 = (dt ** 5) / 20.0
            dt4 = (dt ** 4) / 8.0
            dt3 = (dt ** 3) / 6.0
            dt2_half = (dt ** 2) / 2.0
            dt3_third = (dt ** 3) / 3.0

            Q_i = np.array([
                [dt5, dt4, dt3],
                [dt4, dt3_third, dt2_half],
                [dt3, dt2_half, dt]
            ], dtype=np.float32) * self.process_noise_base

            Q = np.zeros((9, 9), dtype=np.float32)
            for i in range(3):
                row_idx = [i, i+3, i+6]
                for r_l, r_g in enumerate(row_idx):
                    for c_l, c_g in enumerate(row_idx):
                        Q[r_g, c_g] = Q_i[r_l, c_l]

            state = np.dot(F, state)
            P = np.dot(np.dot(F, P), F.T) + Q

            z = np.array([hk["x"], hk["y"], hk["z"]], dtype=np.float32)
            y_residual = z - np.dot(self.H, state)
            S = np.dot(np.dot(self.H, P), self.H.T) + self.R
            K_gain = np.dot(np.dot(P, self.H.T), np.linalg.inv(S))
            state = state + np.dot(K_gain, y_residual)
            P = np.dot(np.eye(9) - np.dot(K_gain, self.H), P)

            t_prev = t_curr

        # 3. 推理更新：如果 target_t != t_prev，先执行时间差的外推预测
        dt_final = target_t - t_prev
        if dt_final != 0.0:
            F_final = np.eye(9)
            dt_f_sq = 0.5 * (dt_final ** 2)
            F_final[0, 3] = dt_final
            F_final[0, 6] = dt_f_sq
            F_final[1, 4] = dt_final
            F_final[1, 7] = dt_f_sq
            F_final[2, 5] = dt_final
            F_final[2, 8] = dt_f_sq
            F_final[3, 6] = dt_final
            F_final[4, 7] = dt_final
            F_final[5, 8] = dt_final
            state = np.dot(F_final, state)

        # 4. 【交互校准核心点】将用户修正作为超低测量噪声 R_calib 的观测输入，强制迭代更新
        z_calib = np.array(calib_pos, dtype=np.float32)
        y_res_calib = z_calib - np.dot(self.H, state)

        # 用户校准的高置信度：将观测协方差 R 降至 0.001 (或者从配置读取)
        r_calib_noise = float(self.config.get("temporal_aligner.calib_noise_cov", 0.001))
        R_calib = np.eye(3) * r_calib_noise

        S_calib = np.dot(np.dot(self.H, P), self.H.T) + R_calib
        K_calib = np.dot(np.dot(P, self.H.T), np.linalg.inv(S_calib))

        state = state + np.dot(K_calib, y_res_calib)

        return {
            "x": float(state[0]),
            "y": float(state[1]),
            "z": float(state[2]),
            "vx": float(state[3]),
            "vy": float(state[4]),
            "vz": float(state[5]),
            "ax": float(state[6]),
            "ay": float(state[7]),
            "az": float(state[8])
        }
