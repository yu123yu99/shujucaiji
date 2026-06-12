import { useState, useEffect } from 'react';
import { apiService } from '../services/api';
import { projectLidarToCamera, projectCameraToLidar } from '../components/calibration';

/**
 * 跨模态 3D 联合标定与投影逻辑 Hook
 */
export function useCalibrationProjection({
  showToast,
  boxPos,
  setBoxPos,
  boxSize,
  setBoxSize,
  boxYaw,
  setBoxYaw,
  imageRef,
  canvasRef
}) {
  const [calibration, setCalibration] = useState({
    T: { x: 0.0, y: 0.3, z: -0.8 },
    pitch: 12.0,
    K: { fx: 520, fy: 520, cx: 320, cy: 240 },
    groundZ: -1.5
  });
  const [showCalibPanel, setShowCalibPanel] = useState(false);

  const loadCalibrationSettings = async () => {
    try {
      const data = await apiService.getCalibrationSettings();
      if (data) {
        setCalibration(data);
      }
    } catch (err) {
      console.error("加载相机标定参数失败:", err);
    }
  };

  useEffect(() => {
    loadCalibrationSettings();
  }, []);

  const handleSaveCalibration = async () => {
    try {
      await apiService.saveCalibrationSettings(calibration);
      showToast("相机标定参数已成功一键同步保存到云端数据库中！", "success");
    } catch (err) {
      showToast(`保存标定参数失败: ${err.message}`, "error");
    }
  };

  const handleEstimate3D = (nx, ny, label) => {
    const lidarPos = projectCameraToLidar(nx, ny, calibration);
    const sizes = {
      car: { w: 1.8, h: 1.6, d: 4.0 },
      pedestrian: { w: 0.6, h: 1.7, d: 0.8 },
      cyclist: { w: 0.6, h: 1.7, d: 1.6 }
    };
    const size = sizes[label.toLowerCase()] || { w: 1.8, h: 1.6, d: 2.0 };

    setBoxPos({
      x: lidarPos.x,
      y: lidarPos.y,
      z: calibration.groundZ + size.h / 2
    });
    setBoxSize(size);
    setBoxYaw(0.0);
    showToast(`✓ 已成功智能逆投影估计 3D 包围框: Class=${label}, X=${lidarPos.x.toFixed(2)}m, Y=${lidarPos.y.toFixed(2)}m`, "success");
  };

  const get3DVerticesProjected = () => {
    const img = imageRef.current;
    const canvas = canvasRef.current;
    if (!img || !canvas || !boxPos || !boxSize) return null;

    const halfW = boxSize.w / 2;
    const halfH = boxSize.h / 2;
    const halfD = boxSize.d / 2;

    const localVertices = [
      { x: -halfW, y: -halfH, z: -halfD }, // 0: 左下后
      { x: halfW, y: -halfH, z: -halfD },  // 1: 右下后
      { x: halfW, y: halfH, z: -halfD },   // 2: 右下前
      { x: -halfW, y: halfH, z: -halfD },  // 3: 左下前
      { x: -halfW, y: -halfH, z: halfD },  // 4: 左上后
      { x: halfW, y: -halfH, z: halfD },   // 5: 右上后
      { x: halfW, y: halfH, z: halfD },    // 6: 右上前
      { x: -halfW, y: halfH, z: halfD }     // 7: 左上前
    ];

    const rotateZ = (x, y, z, angle) => {
      const cos = Math.cos(angle);
      const sin = Math.sin(angle);
      return { x: x * cos - y * sin, y: x * sin + y * cos, z };
    };

    const worldVertices = localVertices.map(v => {
      const rotated = rotateZ(v.x, v.y, v.z, boxYaw);
      return {
        x: rotated.x + boxPos.x,
        y: rotated.y + boxPos.y,
        z: rotated.z + boxPos.z
      };
    });

    const projBox = worldVertices.map(v => projectLidarToCamera(v, calibration));
    if (!projBox.every(v => v.visible)) return null;

    const scale = Math.min(canvas.width / img.naturalWidth, canvas.height / img.naturalHeight);
    const xOffset = (canvas.width - img.naturalWidth * scale) / 2;
    const yOffset = (canvas.height - img.naturalHeight * scale) / 2;

    const canvasPts = projBox.map(pt => ({
      x: pt.u * (img.naturalWidth * scale) + xOffset,
      y: pt.v * (img.naturalHeight * scale) + yOffset
    }));

    return { canvasPts, worldVertices };
  };

  return {
    calibration,
    setCalibration,
    showCalibPanel,
    setShowCalibPanel,
    loadCalibrationSettings,
    handleSaveCalibration,
    handleEstimate3D,
    get3DVerticesProjected
  };
}
