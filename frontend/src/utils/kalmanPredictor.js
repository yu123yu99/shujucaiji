/**
 * 卡尔曼时序外推轨迹仿真与平滑估算器
 */

export const calculatePredictedPath = ({
  boxPos,
  boxYaw,
  predictSteps,
  processNoiseQ,
  measurementNoiseR,
  kalmanModelType,
  velocityLong,
  velocityLat,
  accelerationLong
}) => {
  const path = [];
  let currentX = boxPos.x;
  let currentY = boxPos.y;
  let currentZ = boxPos.z;
  let currentYaw = boxYaw;
  let P = 1.0;
  const dt = 0.2; // 时间步长 0.2s

  // 随步数不确定性协方差膨胀，不确定性协方差 P_cov 从 0.2 开始累积
  let P_cov = 0.2;
  const scale = 0.45; // 不确定度半径缩放系数

  for (let step = 1; step <= predictSteps; step++) {
    const P_pred = P + processNoiseQ;
    const K_gain = P_pred / (P_pred + measurementNoiseR);
    P = (1.0 - K_gain) * P_pred;

    P_cov = P_cov + processNoiseQ;
    const R_k = Math.sqrt(P_cov) * scale;

    if (kalmanModelType === 'ctrv') {
      const speed = Math.hypot(velocityLong, velocityLat);
      const yawRate = 0.15 * (1.0 - K_gain);
      if (Math.abs(yawRate) > 1e-4) {
        currentX += (speed / yawRate) * (Math.sin(currentYaw + yawRate * dt) - Math.sin(currentYaw));
        currentY += (speed / yawRate) * (-Math.cos(currentYaw + yawRate * dt) + Math.cos(currentYaw));
      } else {
        currentX += speed * Math.cos(currentYaw) * dt;
        currentY += speed * Math.sin(currentYaw) * dt;
      }
      currentYaw += yawRate * dt;
    } else {
      const vX = velocityLong * Math.cos(currentYaw) - velocityLat * Math.sin(currentYaw);
      const vY = velocityLong * Math.sin(currentYaw) + velocityLat * Math.cos(currentYaw);
      const aX = accelerationLong * Math.cos(currentYaw);
      const aY = accelerationLong * Math.sin(currentYaw);
      currentX += vX * dt + 0.5 * aX * dt * dt;
      currentY += vY * dt + 0.5 * aY * dt * dt;
    }
    currentZ += 0.05 * Math.sin(step * 0.8) * K_gain;

    path.push({ x: currentX, y: currentY, z: currentZ, R_k, step });
  }
  return path;
};
