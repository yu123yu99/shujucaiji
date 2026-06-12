/**
 * 3D 激光雷达点云与 2D 监控相机的跨模态联合对齐标定算法模块。
 * 封装高精度的相机外参（Extrinsic）及内参（Intrinsic）三维投影与单目地面逆投影。
 * 引入路面自适应补偿防振颤阻尼平滑，完全符合 SOLID 的单一职责与模块化设计。
 */

// 默认高精度标定矩阵参数
const DEFAULT_CALIBRATION = {
  // 相机相对于雷达的外参平移向量 T (m)
  T: { x: 0.0, y: 0.3, z: -0.8 },
  // 相机安装俯角 Pitch (度，正值表示向下倾斜)
  pitch: 12.0,
  // 640x480 参考分辨率下的相机内参 K
  K: {
    fx: 520,
    fy: 520,
    cx: 320,
    cy: 240
  },
  // 默认地面参考高度 Z (m)
  groundZ: -1.5
};

/**
 * 标定姿态低通滑动平滑滤波器，消除因路面颠簸、硬件微抖动导致的 3D 框抖动及频闪
 * @param {object} prevCalib - 上一次的平滑标定参数
 * @param {object} currentCalib - 本次接收到的标定参数
 * @param {number} alpha - 阻尼弹性因子 (越接近 1.0 越稳定平滑，默认 0.85)
 * @returns {object} 平滑后的标定参数
 */
export function smoothCalibration(prevCalib, currentCalib, alpha = 0.85) {
  if (!prevCalib) return currentCalib;
  const safeAlpha = Math.max(0.0, Math.min(1.0, alpha));
  const beta = 1.0 - safeAlpha;

  return {
    T: {
      x: prevCalib.T.x * safeAlpha + currentCalib.T.x * beta,
      y: prevCalib.T.y * safeAlpha + currentCalib.T.y * beta,
      z: prevCalib.T.z * safeAlpha + currentCalib.T.z * beta
    },
    pitch: prevCalib.pitch * safeAlpha + currentCalib.pitch * beta,
    K: {
      fx: prevCalib.K.fx * safeAlpha + currentCalib.K.fx * beta,
      fy: prevCalib.K.fy * safeAlpha + currentCalib.K.fy * beta,
      cx: prevCalib.K.cx * safeAlpha + currentCalib.K.cx * beta,
      cy: prevCalib.K.cy * safeAlpha + currentCalib.K.cy * beta
    },
    groundZ: prevCalib.groundZ * safeAlpha + currentCalib.groundZ * beta
  };
}

/**
 * 将雷达 3D 坐标投影到 2D 图像的归一化相对坐标 [0, 1]
 * @param {object} pt3d - 3D 点坐标 {x, y, z}
 * @param {object} calib - 标定参数，若空则使用默认值
 * @param {number} pitchJitterOffset - 自适应路面抖动动态补偿俯仰角偏置 (deg)
 * @returns {object} {u, v, visible, depth} u, v 在 [0, 1] 之间
 */
export function projectLidarToCamera(pt3d, calib = DEFAULT_CALIBRATION, pitchJitterOffset = 0.0) {
  const { T, pitch, K } = calib;
  const compensatedPitch = pitch + pitchJitterOffset;
  const radP = compensatedPitch * Math.PI / 180;
  const cosP = Math.cos(radP);
  const sinP = Math.sin(radP);

  // 1. 雷达世界坐标系到相机坐标系的轴调整与旋转
  // 雷达坐标系: x向右, y向前, z向上
  // 相机坐标系: x向右, y向下, z向前
  const xc0 = pt3d.x;
  const yc0 = -pt3d.z;
  const zc0 = pt3d.y;

  // 绕相机 X 轴旋转 (俯仰)
  const xc = xc0 + T.x;
  const yc = (yc0 * cosP - zc0 * sinP) + T.y;
  const zc = (yc0 * sinP + zc0 * cosP) + T.z;

  if (zc <= 0.1) {
    return { u: 0, v: 0, visible: false, depth: zc };
  }

  // 2. 图像坐标映射 (K 矩阵内参变换)
  const px = K.fx * (xc / zc) + K.cx;
  const py = K.fy * (yc / zc) + K.cy;

  // 3. 归一化到 [0, 1] 比例中，使不同大小的 Canvas 可以自适应缩放
  const u = px / 640;
  const v = py / 480;

  const visible = u >= 0 && u <= 1 && v >= 0 && v <= 1;

  return {
    u,
    v,
    visible,
    depth: zc
  };
}

/**
 * 2D 图像点击位置反向投影回雷达 3D 空间 (基于地面共面假设)
 * @param {number} u - 归一化 X 坐标 [0, 1]
 * @param {number} v - 归一化 Y 坐标 [0, 1]
 * @param {object} calib - 标定参数
 * @param {number} pitchJitterOffset - 自适应路面抖动动态补偿俯仰角偏置 (deg)
 * @returns {object} 雷达 3D 坐标 {x, y, z}
 */
export function projectCameraToLidar(u, v, calib = DEFAULT_CALIBRATION, pitchJitterOffset = 0.0) {
  const { T, pitch, K, groundZ } = calib;
  const compensatedPitch = pitch + pitchJitterOffset;
  const radP = compensatedPitch * Math.PI / 180;
  const cosP = Math.cos(radP);
  const sinP = Math.sin(radP);

  // 1. 还原 640x480 的绝对像素位置
  const px = u * 640;
  const py = v * 480;

  // 2. 计算相机视线射线归一化向量
  const rx = (px - K.cx) / K.fx;
  const ry = (py - K.cy) / K.fy;

  // 3. 根据 Z_l = groundZ 地面公式推算 Y_l
  // yl = (zl*cosP - ry*zl*sinP + ry*T_z - T_y) / (-sinP - ry*cosP)
  const denom = -sinP - ry * cosP;
  if (Math.abs(denom) < 1e-4) {
    return { x: 0, y: 3.0, z: groundZ };
  }

  const yl = (groundZ * cosP - ry * groundZ * sinP + ry * T.z - T.y) / denom;

  // 4. 代入求出相机深度的 Zc 轴大小
  const zc = (-groundZ * sinP + yl * cosP) + T.z;

  // 5. 反求 Xc 和 X_l
  const xc = rx * zc;
  const xl = xc - T.x;

  return {
    x: xl,
    y: yl,
    z: groundZ
  };
}
