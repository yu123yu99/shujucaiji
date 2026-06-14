import { useEffect, useRef, useState } from 'react';

/**
 * 端侧 ONNX Runtime Web WebGL 硬件加速模型载入与目标物体拟合自定义 Hook
 */
export function useOrtWebFitting({ showToast }) {
  const [ortLoaded, setOrtLoaded] = useState(false);
  const [ortLoading, setOrtLoading] = useState(false);
  const ortSessionRef = useRef(null);

  const loadOrtSession = async () => {
    try {
      if (!window.ort) return false;
      console.log("[ORT-Web] Initializing local fitted OBB session...");
      const session = await window.ort.InferenceSession.create('/model-assets/bbox_fitter.onnx', {
        executionProviders: ['webgl', 'wasm']
      });
      ortSessionRef.current = session;
      setOrtLoaded(true);
      console.log("[ORT-Web] Local OBB fitting model loaded successfully.");
      return true;
    } catch (err) {
      ortSessionRef.current = null;
      setOrtLoaded(false);
      console.warn("[ORT-Web] Local fitting model is unavailable; falling back to manual 3D tuning.", err);
      return false;
    }
  };

  useEffect(() => {
    if (window.ort) {
      setOrtLoading(true);
      loadOrtSession().finally(() => setOrtLoading(false));
      return;
    }

    setOrtLoading(true);
    const script = document.createElement('script');
    script.src = 'https://cdn.jsdelivr.net/npm/onnxruntime-web/dist/ort.min.js';
    script.async = true;
    script.onload = () => {
      loadOrtSession().finally(() => setOrtLoading(false));
    };
    script.onerror = () => {
      setOrtLoaded(false);
      console.warn("[ORT-Web] Failed to load ort.js CDN resource.");
      setOrtLoading(false);
    };
    document.body.appendChild(script);
  }, []);

  const runOrtWebFitting = async ({
    points,
    boxPos,
    boxSize,
    boxYaw,
    setBoxPos,
    setBoxSize,
    setBoxYaw,
    sendBBoxMovement
  }) => {
    if (!window.ort || !ortSessionRef.current) {
      showToast("ORT-Web 引擎或端侧拟合模型尚未就绪", "warning");
      return;
    }
    if (!points || points.length === 0) {
      showToast("当前视口内无有效点云数据，无法进行拟合", "warning");
      return;
    }

    try {
      let sumX = 0, sumY = 0, sumZ = 0;
      let minX = Infinity, maxX = -Infinity;
      let minY = Infinity, maxY = -Infinity;
      let minZ = Infinity, maxZ = -Infinity;

      points.forEach(pt => {
        sumX += pt.x; sumY += pt.y; sumZ += pt.z;
        if (pt.x < minX) minX = pt.x; if (pt.x > maxX) maxX = pt.x;
        if (pt.y < minY) minY = pt.y; if (pt.y > maxY) maxY = pt.y;
        if (pt.z < minZ) minZ = pt.z; if (pt.z > maxZ) maxZ = pt.z;
      });

      const cx = sumX / points.length;
      const cy = sumY / points.length;
      const cz = sumZ / points.length;
      const dx = maxX - minX;
      const dy = maxY - minY;
      const dz = maxZ - minZ;

      let varSumX = 0, varSumY = 0, varSumZ = 0;
      let inBoxCount = 0;

      const cosY = Math.cos(boxYaw);
      const sinY = Math.sin(boxYaw);

      points.forEach(pt => {
        varSumX += Math.pow(pt.x - cx, 2);
        varSumY += Math.pow(pt.y - cy, 2);
        varSumZ += Math.pow(pt.z - cz, 2);

        const lX = (pt.x - boxPos.x) * cosY + (pt.y - boxPos.y) * sinY;
        const lY = -(pt.x - boxPos.x) * sinY + (pt.y - boxPos.y) * cosY;
        const lZ = pt.z - boxPos.z;
        if (Math.abs(lX) <= boxSize.w/2 && Math.abs(lY) <= boxSize.h/2 && Math.abs(lZ) <= boxSize.d/2) {
          inBoxCount++;
        }
      });

      const varX = varSumX / points.length;
      const varY = varSumY / points.length;
      const varZ = varSumZ / points.length;
      const countRatio = inBoxCount / points.length;

      const inputData = new Float32Array([cx, cy, cz, dx, dy, dz, countRatio, varX, varY, varZ]);
      const tensorInput = new window.ort.Tensor('float32', inputData, [1, 10]);

      const outputMap = await ortSessionRef.current.run({ input_features: tensorInput });
      const outputTensor = outputMap.fitted_bbox;
      const outputData = outputTensor.data; // [x, y, z, w, l, h, yaw]

      const predX = outputData[0];
      const predY = outputData[1];
      const predZ = outputData[2];
      const predW = Math.max(0.2, outputData[3]);
      const predL = Math.max(0.2, outputData[4]);
      const predH = Math.max(0.2, outputData[5]);
      const predYaw = outputData[6];

      setBoxPos({ x: predX, y: predY, z: predZ });
      setBoxSize({ w: predW, h: predL, d: predH });
      setBoxYaw(predYaw);

      showToast("ORT-Web 端侧本地目标拟合成功", "success");

      if (sendBBoxMovement) {
        sendBBoxMovement(
          { x: predX, y: predY, z: predZ },
          { w: predW, h: predL, d: predH },
          predYaw
        );
      }
    } catch (err) {
      console.error("[ORT-Web] Local fitting inference error:", err);
      showToast(`端侧拟合失败: ${err.message}`, "error");
    }
  };

  return {
    ortLoaded,
    ortLoading,
    runOrtWebFitting
  };
}
