import { useState } from 'react';
import { apiService } from '../services/api';

/**
 * 3D 时序卡尔曼滤波外推控制逻辑 Hook
 */
export function useTemporalExtrapolation({
  selectedImage,
  images,
  boxPos,
  boxSize,
  boxYaw,
  annotationLabel = 'object',
  showToast
}) {
  const [extrapolateFrames, setExtrapolateFrames] = useState(5);
  const [extrapolateVLong, setExtrapolateVLong] = useState(0.25);
  const [extrapolateVLat, setExtrapolateVLat] = useState(0.0);
  const [isExtrapolating, setIsExtrapolating] = useState(false);
  const [modelType, setModelType] = useState('ca');                     // 运动模型类型 (ca/ctrv)
  const [qNoise, setQNoise] = useState(0.05);                           // 卡尔曼过程噪声协方差 Q
  const [rNoise, setRNoise] = useState(0.20);                           // 卡尔曼测量噪声协方差 R
  const [extrapolateALong, setExtrapolateALong] = useState(0.0);       // 纵向加速度 a_long
  const [extrapolateALat, setExtrapolateALat] = useState(0.0);         // 侧向加速度 a_lat
  const resolvedAnnotationLabel = String(annotationLabel || 'object').trim() || 'object';

  const handleTemporalExtrapolate = async () => {
    if (!selectedImage) {
      showToast("未检测到有效的当前标注图片", "warning");
      return;
    }
    const currentIndex = images.findIndex(img => img.id === selectedImage.id);
    if (currentIndex === -1) {
      showToast("无法在数据大盘中定位当前图像序列", "error");
      return;
    }
    const targetImages = images.slice(currentIndex + 1, currentIndex + 1 + extrapolateFrames);
    if (targetImages.length === 0) {
      showToast("当前帧已是序列最后一帧，无法进行时序外推", "warning");
      return;
    }

    try {
      setIsExtrapolating(true);
      showToast(`正在启动高精 CTRV 自适应卡尔曼时序外推...`, "info");

      const res = await apiService.extrapolateCtrv(
        { x: boxPos.x, y: boxPos.y, z: boxPos.z },
        { w: boxSize.w, h: boxSize.h, d: boxSize.d },
        boxYaw,
        targetImages.length,
        extrapolateVLong,
        extrapolateVLat,
        0.0, // 航向角变化率
        [],  // 误差反馈自适应
        modelType,
        qNoise,
        rNoise,
        extrapolateALong,
        extrapolateALat
      );

      if (res.status === 'success' && res.results) {
        for (let step = 1; step <= targetImages.length; step++) {
          const targetImg = targetImages[step - 1];
          const extResult = res.results[step - 1];

          // 写入并持久化至对应的后续时序序列帧中
          await apiService.saveLidarAnnotation(
            targetImg.id,
            resolvedAnnotationLabel,
            extResult.pos,
            extResult.size,
            extResult.yaw
          );
        }
        showToast(`🛸 CTRV 非线性卡尔曼外推成功！已完美补全并平滑后续 ${targetImages.length} 帧 3D 边界框。`, "success");
      } else {
        throw new Error("外推服务返回了异常状态或空结果。");
      }
    } catch (err) {
      showToast(`时序外推失败: ${err.message}`, "error");
    } finally {
      setIsExtrapolating(false);
    }
  };

  return {
    extrapolateFrames,
    setExtrapolateFrames,
    extrapolateVLong,
    setExtrapolateVLong,
    extrapolateVLat,
    setExtrapolateVLat,
    isExtrapolating,
    modelType,
    setModelType,
    qNoise,
    setQNoise,
    rNoise,
    setRNoise,
    extrapolateALong,
    setExtrapolateALong,
    extrapolateALat,
    setExtrapolateALat,
    handleTemporalExtrapolate
  };
}
