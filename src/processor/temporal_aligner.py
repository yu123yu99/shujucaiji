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
    Multimodal Temporal Sensor Aligner (Kalman Filter + Linear LERP Strategy)
    Smooths high-frequency camera-to-lidar BBox trajectories and auto-aligns sampling time gaps.
    """
    def __init__(self, config: ConfigManager):
        self.config = config
        
        # Load hyperparameters dynamically from config.yaml, preventing hardcoding
        self.q_noise = float(self.config.get("temporal_aligner.process_noise_cov", 0.05))
        self.r_noise = float(self.config.get("temporal_aligner.measurement_noise_cov", 0.2))
        self.max_len = int(self.config.get("temporal_aligner.max_history_len", 20))
        
        # State covariance P initial, state transition matrix F, observation matrix H
        self.P = np.eye(6) * 1.0  # [x, y, z, vx, vy, vz]
        self.H = np.array([
            [1, 0, 0, 0, 0, 0],
            [0, 1, 0, 0, 0, 0],
            [0, 0, 1, 0, 0, 0]
        ], dtype=np.float32)
        
        # Measurement noise covariance matrix R
        self.R = np.eye(3) * self.r_noise
        
        # Process noise covariance matrix Q
        self.Q = np.eye(6) * self.q_noise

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
        
        # Linear interpolation for rotation yaw angle
        # Simple yaw lerp (ensure shortest path wrapping)
        diff = h2["yaw"] - h1["yaw"]
        diff = (diff + np.pi) % (2 * np.pi) - np.pi
        yaw = h1["yaw"] + diff * factor
        
        return np.array([x, y, z], dtype=np.float32), float(yaw)

    def align_and_smooth(self, history: List[Dict[str, Any]], target_t: float) -> Dict[str, Any]:
        """
        Align historical 3D trajectory to target_t using Linear Interpolation + Kalman Filter state prediction.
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
        
        # 2. Initialize Kalman State Vector [x, y, z, vx, vy, vz]^T
        # First state starts at history[0]
        h0 = history[0]
        state = np.array([h0["x"], h0["y"], h0["z"], 0.0, 0.0, 0.0], dtype=np.float32)
        P = self.P.copy()
        
        # 3. Iteratively execute prediction and measurement updates over history timeline
        t_prev = h0["timestamp"]
        
        for k in range(1, len(history)):
            hk = history[k]
            t_curr = hk["timestamp"]
            dt = t_curr - t_prev
            if dt <= 0.0:
                continue
                
            # A. State Transition Matrix F setup
            F = np.eye(6)
            F[0, 3] = dt
            F[1, 4] = dt
            F[2, 5] = dt
            
            # B. Prediction Step
            state = np.dot(F, state)
            P = np.dot(np.dot(F, P), F.T) + self.Q
            
            # C. Measurement Update Step (using history pose measurements)
            z = np.array([hk["x"], hk["y"], hk["z"]], dtype=np.float32)
            y_residual = z - np.dot(self.H, state)
            
            # Innovation Covariance S
            S = np.dot(np.dot(self.H, P), self.H.T) + self.R
            # Kalman Gain K
            K_gain = np.dot(np.dot(P, self.H.T), np.linalg.inv(S))
            
            # Update state and covariance
            state = state + np.dot(K_gain, y_residual)
            P = np.dot(np.eye(6) - np.dot(K_gain, self.H), P)
            
            t_prev = t_curr
            
        # 4. Perform final projection step from last observation to target_t if target_t > t_prev
        dt_final = target_t - t_prev
        if dt_final > 0.0:
            F_final = np.eye(6)
            F_final[0, 3] = dt_final
            F_final[1, 4] = dt_final
            F_final[2, 5] = dt_final
            state = np.dot(F_final, state)
            
        # 5. Integrate Kalman position with interpolated rotation and return aligned state
        return {
            "x": float(state[0]),
            "y": float(state[1]),
            "z": float(state[2]),
            "vx": float(state[3]),
            "vy": float(state[4]),
            "vz": float(state[5]),
            "yaw": float(interp_yaw)
        }
