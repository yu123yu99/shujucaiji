import React, { useRef, useEffect, useState } from 'react';
import { gsap } from 'gsap';
import { apiService } from '../services/api';
import { projectCameraToLidar } from './calibration';
import * as THREE from 'three';
import ConsensusDiagnosticsHUD from './ConsensusDiagnosticsHUD';

// HTML5 IndexedDB 点云二级离线持久化缓存助手
const openLidarDB = () => {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('LidarCacheDB', 1);
    request.onupgradeneeded = (e) => {
      const db = e.target.result;
      if (!db.objectStoreNames.contains('pointclouds')) {
        db.createObjectStore('pointclouds', { keyPath: 'imageId' });
      }
    };
    request.onsuccess = (e) => resolve(e.target.result);
    request.onerror = (e) => reject(e.target.error);
  });
};

const getCachedPointCloud = async (imageId) => {
  try {
    const db = await openLidarDB();
    return new Promise((resolve, reject) => {
      const tx = db.transaction('pointclouds', 'readonly');
      const store = tx.objectStore('pointclouds');
      const req = store.get(imageId);
      req.onsuccess = () => resolve(req.result ? req.result.points : null);
      req.onerror = () => reject(req.error);
    });
  } catch (err) {
    console.warn("IndexedDB read error:", err);
    return null;
  }
};

const setCachedPointCloud = async (imageId, points) => {
  try {
    const db = await openLidarDB();
    return new Promise((resolve, reject) => {
      const tx = db.transaction('pointclouds', 'readwrite');
      const store = tx.objectStore('pointclouds');
      const req = store.put({ imageId, points, timestamp: Date.now() });
      req.onsuccess = () => resolve();
      req.onerror = () => reject(req.error);
    });
  } catch (err) {
    console.warn("IndexedDB write error:", err);
  }
};

// WebGL 顶点着色器
const VERTEX_SHADER_SOURCE = `
  attribute vec4 a_Position; // x, y, z, intensity
  uniform mat4 u_ViewMatrix;
  uniform float u_Zoom;
  uniform float u_Distance;
  uniform float u_Width;
  uniform float u_Height;
  varying float v_Depth;
  varying float v_Intensity;
  varying float v_HeightVal;
  void main() {
      // 先进行雷达世界坐标系的视角矩阵变换
      vec4 pos = u_ViewMatrix * vec4(a_Position.xyz, 1.0);
      float zDist = pos.z + u_Distance;
      v_Depth = pos.z;
      v_Intensity = a_Position.w;
      v_HeightVal = a_Position.z;
      
      if (zDist > 0.1) {
          float factor = u_Zoom / zDist;
          float xProj = pos.x * factor / (u_Width / 2.0);
          float yProj = -pos.y * factor / (u_Height / 2.0);
          gl_Position = vec4(xProj, yProj, -pos.z / 100.0, 1.0);
          // 粒子根据距离远近大小自适应
          gl_PointSize = max(1.5, (1.8 - pos.z * 0.15) * 4.2);
      } else {
          gl_Position = vec4(-2.0, -2.0, -2.0, 1.0);
          gl_PointSize = 0.0;
      }
  }
`;

// WebGL 片元着色器 (荧光霓虹冷光粒子发光效果)
const FRAGMENT_SHADER_SOURCE = `
  precision mediump float;
  varying float v_Depth;
  varying float v_Intensity;
  varying float v_HeightVal;
  uniform int u_ColorMode; // 0: depth, 1: height
  void main() {
      // 霓虹冷光粒子发光效果：计算距离中心点的距离，边缘渐变透明，呈现光斑特效
      float distToCenter = length(gl_PointCoord - vec2(0.5));
      if (distToCenter > 0.5) discard;
      float alpha = (1.0 - distToCenter * 2.0) * 0.9;
      
      vec3 color;
      if (u_ColorMode == 0) {
          // 深度距离透视着色：HSL 变幻
          float dist = sqrt(v_Depth * v_Depth);
          float t = clamp((dist - 0.5) / 5.5, 0.0, 1.0);
          // 霓虹冷光蓝青色到紫罗兰色的梦幻过渡
          color = mix(vec3(0.0, 0.95, 1.0), vec3(0.68, 0.0, 1.0), t);
      } else {
          // 高度着色
          if (v_HeightVal > 0.0) {
              color = vec3(0.96, 0.26, 0.26); // 荧光橙红
          } else if (v_HeightVal > -0.8) {
              color = vec3(0.98, 0.8, 0.08); // 萤草黄
          } else if (v_HeightVal > -1.4) {
              color = vec3(0.13, 0.85, 0.35); // 莹绿色
          } else {
              color = vec3(0.0, 0.75, 0.95); // 冰河蓝
          }
      }
      gl_FragColor = vec4(color, alpha * v_Intensity);
  }
`;

export default function LidarPoint3DViewer({ 
  showToast,
  boxPos: extBoxPos,
  setBoxPos: extSetBoxPos,
  boxSize: extBoxSize,
  setBoxSize: extSetBoxSize,
  boxYaw: extBoxYaw,
  setBoxYaw: extSetBoxYaw,
  imageId,
  calibration: extCalibration,
  setCalibration: extSetCalibration,
  performanceMode
}) {
  const glCanvasRef = useRef(null);
  const threeRef = useRef({
    scene: null,
    camera: null,
    renderer: null,
    points: null,
    bbox: null,
    predictBox: null,
    cameraIndicator: null,
    raycaster: new THREE.Raycaster(),
    mouse: new THREE.Vector2(),
    selectedAxis: null,
    initialBoxPos: null,
    initialBoxSize: null,
    initialBoxYaw: null,
    initialMouseAngle: null,
    dragPlane: new THREE.Plane(),
    dragOffset: new THREE.Vector3(),
    intersection: new THREE.Vector3(),
    gizmo: null,
    bevRenderer: null,
    bevCamera: null,
    frontRenderer: null,
    frontCamera: null,
    sideRenderer: null,
    sideCamera: null,
    predictPathLine: null,
    predSpheres: null,
    activeViewType: null
  });
  const containerRef = useRef(null);
  const calibPanelRef = useRef(null);
  const bevCanvasRef = useRef(null);
  const frontCanvasRef = useRef(null);
  const sideCanvasRef = useRef(null);

  // 标定配置状态的本地兜底与同步绑定
  const [localCalibration, setLocalCalibration] = useState({
    T: { x: 0.0, y: 0.3, z: -0.8 },
    pitch: 12.0,
    K: { fx: 520, fy: 520, cx: 320, cy: 240 },
    groundZ: -1.5
  });
  const calibration = extCalibration !== undefined ? extCalibration : localCalibration;
  const setCalibration = extSetCalibration !== undefined ? extSetCalibration : setLocalCalibration;
  const [currentTheme, setCurrentTheme] = useState(document.body.getAttribute('data-theme') || 'dark');
  const [showCalibPanel, setShowCalibPanel] = useState(false);

  useEffect(() => {
    const observer = new MutationObserver(() => {
      const activeTheme = document.body.getAttribute('data-theme') || 'dark';
      setCurrentTheme(activeTheme);
    });
    observer.observe(document.body, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);
  const [isSavingCalibration, setIsSavingCalibration] = useState(false);

  // GSAP 弹性折叠阻尼动画
  useEffect(() => {
    if (calibPanelRef.current && showCalibPanel) {
      gsap.fromTo(calibPanelRef.current,
        { height: 0, opacity: 0, scaleY: 0.8 },
        { height: 'auto', opacity: 1, scaleY: 1, duration: 0.45, ease: "back.out(1.2)", transformOrigin: "top" }
      );
    }
  }, [showCalibPanel]);
  
  // 3D 视角状态
  const [rotX, setRotX] = useState(0.5); // 绕 X 轴旋转角度 (仰角)
  const [rotY, setRotY] = useState(0.8); // 绕 Y 轴旋转角度 (方位角)
  const [zoom, setZoom] = useState(300); // 缩放比例
  const [distance, setDistance] = useState(6.0); // 视角距离
  
  // 3D Bounding Box 本地兜底状态
  const [localBoxPos, setLocalBoxPos] = useState({ x: 0.0, y: 0.0, z: -0.5 });
  const [localBoxSize, setLocalBoxSize] = useState({ w: 1.2, h: 2.2, d: 1.5 });
  const [localBoxYaw, setLocalBoxYaw] = useState(0.3); // 偏航角
  
  const boxPos = extBoxPos !== undefined ? extBoxPos : localBoxPos;
  const setBoxPos = extSetBoxPos !== undefined ? extSetBoxPos : setLocalBoxPos;
  const boxSize = extBoxSize !== undefined ? extBoxSize : localBoxSize;
  const setBoxSize = extSetBoxSize !== undefined ? extSetBoxSize : setLocalBoxSize;
  const boxYaw = extBoxYaw !== undefined ? extBoxYaw : localBoxYaw;
  const setBoxYaw = extSetBoxYaw !== undefined ? extSetBoxYaw : setLocalBoxYaw;

  // 选项 B：CTRV 卡尔曼预测控制器状态 (100% 连动滑块调节)
  const [kalmanModelType, setKalmanModelType] = useState('ctrv'); // 'ca' | 'ctrv'
  const [predictSteps, setPredictSteps] = useState(8); // 预测步数 N
  const [processNoiseQ, setProcessNoiseQ] = useState(0.05); // 过程噪声 Q
  const [measurementNoiseR, setMeasurementNoiseR] = useState(0.20); // 测量噪声 R
  const [velocityLong, setVelocityLong] = useState(0.8); // 纵向速度 m/s
  const [velocityLat, setVelocityLat] = useState(0.1); // 侧向速度 m/s
  const [accelerationLong, setAccelerationLong] = useState(0.0); // 纵向加速度 m/s^2

  // 卡尔曼时序外推轨迹仿真与平滑估算器 (物理极速响应)
  const calculatePredictedPath = () => {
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

  // 3D 标注框本地平滑缓冲状态，用于 GSAP 阻尼缓动过渡，呈现气压避震器般的平滑特效
  const [smoothBoxPos, setSmoothBoxPos] = useState(boxPos);
  const [smoothBoxSize, setSmoothBoxSize] = useState(boxSize);
  const [smoothBoxYaw, setSmoothBoxYaw] = useState(boxYaw);

  // 3D 标注框位置 (Position) 阻尼反馈
  const MAX_POINTS = 120000;
  const sharedVertexDataRef = useRef(new Float32Array(MAX_POINTS * 4));
  useEffect(() => {
    const targets = { x: smoothBoxPos.x, y: smoothBoxPos.y, z: smoothBoxPos.z };
    gsap.to(targets, {
      x: boxPos.x,
      y: boxPos.y,
      z: boxPos.z,
      duration: 0.16, // 极短阻尼
      ease: "power2.out",
      overwrite: "auto",
      onUpdate: () => {
        setSmoothBoxPos({ x: targets.x, y: targets.y, z: targets.z });
      }
    });
  }, [boxPos.x, boxPos.y, boxPos.z]);

  // 3D 标注框尺寸 (Size) 阻尼反馈
  useEffect(() => {
    const targets = { w: smoothBoxSize.w, h: smoothBoxSize.h, d: smoothBoxSize.d };
    gsap.to(targets, {
      w: boxSize.w,
      h: boxSize.h,
      d: boxSize.d,
      duration: 0.16,
      ease: "power2.out",
      overwrite: "auto",
      onUpdate: () => {
        setSmoothBoxSize({ w: targets.w, h: targets.h, d: targets.d });
      }
    });
  }, [boxSize.w, boxSize.h, boxSize.d]);

  // 3D 标注框偏航角 (Yaw) 阻尼反馈
  useEffect(() => {
    const targets = { yaw: smoothBoxYaw };
    
    // 解决 -PI 到 PI 跨越时的插值抖动与死角
    let targetYaw = boxYaw;
    let diff = targetYaw - smoothBoxYaw;
    while (diff < -Math.PI) {
      targetYaw += 2 * Math.PI;
      diff = targetYaw - smoothBoxYaw;
    }
    while (diff > Math.PI) {
      targetYaw -= 2 * Math.PI;
      diff = targetYaw - smoothBoxYaw;
    }
    
    gsap.to(targets, {
      yaw: targetYaw,
      duration: 0.2, // 旋转稍缓，更有质感
      ease: "power2.out",
      overwrite: "auto",
      onUpdate: () => {
        let y = targets.yaw;
        // 维持在 [-PI, PI] 范围内
        while (y > Math.PI) y -= 2 * Math.PI;
        while (y < -Math.PI) y += 2 * Math.PI;
        setSmoothBoxYaw(y);
      }
    });
  }, [boxYaw]);

  // 在切换图片帧时，无阻尼直接重置平滑状态，防止历史框发生慢速漂移
  useEffect(() => {
    setSmoothBoxPos(boxPos);
    setSmoothBoxSize(boxSize);
    setSmoothBoxYaw(boxYaw);
  }, [imageId]);

  // 下游 ONNX 感知模型推理与高精 3D IoU 评估套件状态
  const [predBox, setPredBox] = useState(null);
  const [iou3D, setIou3D] = useState(null);
  const [modelLoading, setModelLoading] = useState(false);
  const [showDownstreamPanel, setShowDownstreamPanel] = useState(false);

  const [points, setPoints] = useState([]);
  const [isDragging, setIsDragging] = useState(false);
  const dragStart = useRef({ x: 0, y: 0 });

  const [isSmoothMode, setIsSmoothMode] = useState(false);
  const lowFpsCountRef = useRef(0);
  const highFpsCountRef = useRef(0);
  const lastSmoothModeRef = useRef(false);

  // 用于估算实时交互帧率 (FPS) 的 refs
  const lastRenderTimeRef = useRef(performance.now());
  const fpsRef = useRef(60);

  // 3D 点云高阶控制算子参数状态
  const [voxelSize, setVoxelSize] = useState(0.05); // 体素网格大小
  const [minIntensity, setMinIntensity] = useState(0.0); // 反射率低通滤波阈值
  const [intensitySizeScale, setIntensitySizeScale] = useState(0.5); // 反射率对点大小的影响因子
  const [intensityBlend, setIntensityBlend] = useState(0.3); // 反射率颜色混合因子
  
  // 选项 A & C：多人 WebSocket 协作与 ORT-Web 端侧推理相关的状态与 Refs
  const [lockedBBoxes, setLockedBBoxes] = useState({}); // 记录被其他标注员占用的 BBox 实体锁: { [box_id]: username }
  const [isLockedByOther, setIsLockedByOther] = useState(false);
  const [lockedByUsername, setLockedByUsername] = useState('');
  const myUsername = useRef(`Annotator_${Math.floor(1000 + Math.random() * 9000)}`).current;
  const wsRef = useRef(null);

  const [ortLoaded, setOrtLoaded] = useState(false);
  const [ortLoading, setOrtLoading] = useState(false);
  const ortSessionRef = useRef(null);

  const [xMin, setXMin] = useState(-4.0);
  const [xMax, setXMax] = useState(4.0);
  const [yMin, setYMin] = useState(-4.0);
  const [yMax, setYMax] = useState(4.0);
  const [zMin, setZMin] = useState(-2.0);
  const [zMax, setZMax] = useState(2.0);
  
  // 原始模拟生成的点云（提供过滤的基础集）
  const [originalPoints, setOriginalPoints] = useState([]);
  const [isProcessing, setIsProcessing] = useState(false);

  // 3D 点云滤波及透视深度着色状态
  const [hideGround, setHideGround] = useState(false);
  const [colorMode, setColorMode] = useState('depth'); // 'depth' 或 'height'
  const [groundIndices, setGroundIndices] = useState(new Set());
  const [groundPlane, setGroundPlane] = useState([0, 0, 1, 1.5]); // A, B, C, D 默认 Z = -1.5
  const [groundSnapEnabled, setGroundSnapEnabled] = useState(true); // 默认开启磁吸贴地
  const [showMonitorPanel, setShowMonitorPanel] = useState(true); // 3D三视图联动监视器折叠控制状态

  // WebGL 状态管理引用（引入双缓冲与常驻显存优化）
  const glRef = useRef(null);
  const programRef = useRef(null);
  const bufferRef = useRef(null);
  const activeBufferRef = useRef(null);
  const backBufferRef = useRef(null);
  const lastPointsRef = useRef(null);
  const lastHideGroundRef = useRef(null);
  const lastPerformanceModeRef = useRef(null);
  const lastDistanceRef = useRef(null);
  const vertexCountRef = useRef(0);

  // 三视图已完全重构为 Three.js WebGL 3D 正交投影视角，共享核心 Scene，无缝联动
  // 平面拟合 RANSAC 算法 (融入 CPU 帧率防护罩与自适应降采样)
  const runRansacGroundSegmentation = (pts, iterations = 60, threshold = 0.15) => {
    if (pts.length < 3) return { groundIndices: new Set(), plane: [0, 0, 1, 1.5] };
    
    // CPU 帧率防护：对于特大点云，在 CPU 端等间距抽样至 4000 点以下再进行 RANSAC 平面拟合，将运算开销控制在毫秒级
    const isLargeData = pts.length > 8000;
    const processPts = isLargeData 
      ? pts.filter((_, idx) => idx % Math.ceil(pts.length / 4000) === 0)
      : pts;
      
    let bestPlane = [0, 0, 1, 1.5]; 
    let maxInliers = 0;
    let bestInliers = new Set();
    
    for (let i = 0; i < iterations; i++) {
      const idx1 = Math.floor(Math.random() * processPts.length);
      let idx2 = Math.floor(Math.random() * processPts.length);
      let idx3 = Math.floor(Math.random() * processPts.length);
      while (idx2 === idx1) idx2 = Math.floor(Math.random() * processPts.length);
      while (idx3 === idx1 || idx3 === idx2) idx3 = Math.floor(Math.random() * processPts.length);
      
      const p1 = processPts[idx1];
      const p2 = processPts[idx2];
      const p3 = processPts[idx3];
      
      const A = (p2.y - p1.y) * (p3.z - p1.z) - (p2.z - p1.z) * (p3.y - p1.y);
      const B = (p2.z - p1.z) * (p3.x - p1.x) - (p2.x - p1.x) * (p3.z - p1.z);
      const C = (p2.x - p1.x) * (p3.y - p1.y) - (p2.y - p1.y) * (p3.x - p1.x);
      const D = -(A * p1.x + B * p1.y + C * p1.z);
      
      const len = Math.sqrt(A * A + B * B + C * C);
      if (len === 0) continue;
      
      const normalA = A / len;
      const normalB = B / len;
      const normalC = C / len;
      const normalD = D / len;
      
      if (Math.abs(normalC) < 0.8) continue;
      
      let inliers = new Set();
      // 这里依旧在大点云上评估 inliers 以保障平面法线掩膜的完整性
      for (let j = 0; j < pts.length; j++) {
        const p = pts[j];
        const dist = Math.abs(normalA * p.x + normalB * p.y + normalC * p.z + normalD);
        if (dist < threshold) {
          inliers.add(j);
        }
      }
      
      if (inliers.size > maxInliers) {
        maxInliers = inliers.size;
        bestInliers = inliers;
        bestPlane = [normalA, normalB, normalC, normalD];
      }
    }
    return { groundIndices: bestInliers, plane: bestPlane };
  };

  // 1. 模拟生成原始雷达点云二进制字节流 (用于仿真服务器 ArrayBuffer 二进制流数据)
  const generateRawPointCloudArrayBuffer = (id) => {
    const pointsList = [];
    const idFactor = (id % 5) * 0.1;
    
    // 地面点 (Z = -1.5)
    for (let x = -4; x <= 4; x += 0.4) {
      for (let y = -4; y <= 4; y += 0.4) {
        pointsList.push(x, y, -1.5, 0.3 + Math.random() * 0.2);
      }
    }
    // 障碍物点（中心位置因 id 发生微移，展示多帧差异）
    const cx = 0.2 + idFactor;
    const cy = 2.0;
    const cz = -0.5;
    const carW = 1.0, carH = 2.0, carD = 1.2;
    const cosY = Math.cos(0.3);
    const sinY = Math.sin(0.3);
    
    for (let i = 0; i < 600; i++) {
      const u = Math.random() - 0.5;
      const v = Math.random() - 0.5;
      const w = Math.random() - 0.5;
      
      const localX = u * carW;
      const localY = v * carH;
      const localZ = w * carD;
      
      const worldX = cx + (localX * cosY - localY * sinY);
      const worldY = cy + (localX * sinY + localY * cosY);
      const worldZ = cz + localZ;
      
      pointsList.push(worldX, worldY, worldZ, 0.7 + Math.random() * 0.3);
    }
    
    // LiDAR rings
    for (let r = 1.0; r < 5.0; r += 0.8) {
      const ringPointsCount = Math.floor(r * 40);
      for (let angle = 0; angle < Math.PI * 2; angle += (Math.PI * 2) / ringPointsCount) {
        pointsList.push(Math.cos(angle) * r, Math.sin(angle) * r, -1.5 + Math.sin(r * 2) * 0.05, 0.4);
      }
    }
    
    const floatArr = new Float32Array(pointsList);
    return floatArr.buffer;
  };

  // 1.1 激光雷达点云离线预载与 Web Worker 并发解析
  useEffect(() => {
    if (!imageId) return;
    
    let isMounted = true;
    const worker = new Worker('/pointcloud_worker.js');
    
    const loadPointCloud = async (targetId, isPreload = false) => {
      // A. 优先尝试从本地 IndexedDB 缓存读取已解析数据
      const cached = await getCachedPointCloud(targetId);
      if (cached) {
        if (!isPreload && isMounted) {
          setOriginalPoints(cached);
          preloadNextFrames(targetId);
        }
        return;
      }
      
      // B. 缓存未命中，在后台 Worker 中进行并发直通滤波与体素压缩解压
      const buffer = generateRawPointCloudArrayBuffer(targetId);
      
      worker.onmessage = (e) => {
        const { status, points: parsedPoints, error } = e.data;
        if (status === 'success') {
          // 写入本地缓存以备后续秒切帧
          setCachedPointCloud(targetId, parsedPoints);
          if (!isPreload && isMounted) {
            setOriginalPoints(parsedPoints);
            preloadNextFrames(targetId);
          }
        } else {
          console.error("[Lidar Worker] Parallel decompression failed:", error);
        }
      };
      
      worker.postMessage({
        data: buffer,
        voxelSize: voxelSize,
        xMin: xMin,
        xMax: xMax,
        yMin: yMin,
        yMax: yMax,
        zMin: zMin,
        zMax: zMax,
        minIntensity: minIntensity
      });
    };
    
    const preloadNextFrames = (currentId) => {
      const nextId1 = parseInt(currentId) + 1;
      const nextId2 = parseInt(currentId) + 2;
      
      // 延迟预载，防止抢占主渲染线程
      setTimeout(() => {
        loadPointCloud(nextId1, true);
        loadPointCloud(nextId2, true);
      }, 500);
    };
    
    // 执行当前图像帧点云获取
    loadPointCloud(imageId);
    
    // 入场动效
    gsap.fromTo(containerRef.current,
      { opacity: 0, scale: 0.97 },
      { opacity: 1, scale: 1, duration: 0.5, ease: "power2.out" }
    );
    
    return () => {
      isMounted = false;
      worker.terminate();
    };
  }, [imageId, voxelSize, xMin, xMax, yMin, yMax, zMin, zMax, minIntensity]);

  // 1.2. 跨模态 3D 历史标注数据物理自动加载回显机制
  useEffect(() => {
    if (!imageId) return;
    const loadLidarAnnotations = async () => {
      try {
        const res = await apiService.getLidarAnnotations(imageId);
        if (res && res.annotations && res.annotations.length > 0) {
          const ann = res.annotations[0];
          setBoxPos(ann.box_pos);
          setBoxSize(ann.box_size);
          setBoxYaw(ann.box_yaw);
        }
      } catch (err) {
        console.error("加载3D标注数据失败:", err);
      }
    };
    loadLidarAnnotations();
  }, [imageId]);

  // 选项 A：多人实时协作 WebSocket 广播与锁机制
  useEffect(() => {
    if (!imageId) return;
    
    // 建立 WebSocket 协作长连接
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws`;
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      console.log("[Collaboration WS] WebSocket channel connected successfully.");
      // 发送心跳包
      const pingInterval = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ event: 'ping' }));
        }
      }, 20000);
      ws._pingInterval = pingInterval;
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.image_id !== parseInt(imageId)) return; // 仅过滤并处理当前图片帧

        // 1. 处理加锁失败事件（必须在 username 过滤之前）
        if (msg.event === 'lock_failed') {
          const lockedBy = msg.locked_by || 'Other';
          setLockedBBoxes(prev => ({ ...prev, [msg.box_id]: lockedBy }));
          if (msg.box_id === 'default_box') {
            setIsLockedByOther(true);
            setLockedByUsername(lockedBy);
            showToast(`⚠️ 抢锁失败！标注员 ${lockedBy} 已提前占有该实体的分布式租约锁`, "warning");
            
            // 强制取消拖拽与还原位置状态，实现优雅的并发自愈
            threeRef.current.selectedAxis = null;
            threeRef.current.activeViewType = null;
            setIsDragging(false);
            if (threeRef.current.initialBoxPos) setBoxPos({ ...threeRef.current.initialBoxPos });
            if (threeRef.current.initialBoxSize) setBoxSize({ ...threeRef.current.initialBoxSize });
            if (threeRef.current.initialBoxYaw !== undefined) setBoxYaw(threeRef.current.initialBoxYaw);
          }
          return;
        }

        if (msg.username === myUsername) return; // 过滤掉由自己广播的事件

        if (msg.event === 'lock_bbox_entity') {
          const bId = msg.box_id || 'default_box';
          setLockedBBoxes(prev => ({ ...prev, [bId]: msg.username }));
          if (bId === 'default_box') {
            setIsLockedByOther(true);
            setLockedByUsername(msg.username);
            showToast(`🔒 标注员 ${msg.username} 正在编辑此帧，该实体锁已被抢占`, "info");
          }
        } else if (msg.event === 'unlock_bbox_entity') {
          const bId = msg.box_id || 'default_box';
          setLockedBBoxes(prev => {
            const next = { ...prev };
            delete next[bId];
            return next;
          });
          if (bId === 'default_box') {
            setIsLockedByOther(false);
            setLockedByUsername('');
            showToast(`🔓 实体锁定已解除，您可以继续编辑`, "success");
          }
        } else if (msg.event === 'lock_bbox') {
          setIsLockedByOther(true);
          setLockedByUsername(msg.username);
          showToast(`🔒 标注员 ${msg.username} 正在编辑此帧，当前已被临时锁定`, "info");
        } else if (msg.event === 'unlock_bbox') {
          setIsLockedByOther(false);
          setLockedByUsername('');
          showToast(`🔓 协作锁定已解除，您可以继续编辑`, "success");
        } else if (msg.event === 'move_bbox') {
          // 阻尼同步移动位置
          if (msg.box_pos) setBoxPos(msg.box_pos);
          if (msg.box_size) setBoxSize(msg.box_size);
          if (msg.box_yaw !== undefined) setBoxYaw(msg.box_yaw);
        }
      } catch (err) {
        console.error("[Collaboration WS] Error handling collaborative message:", err);
      }
    };

    ws.onclose = () => {
      console.log("[Collaboration WS] WebSocket disconnected.");
      if (ws._pingInterval) clearInterval(ws._pingInterval);
    };

    return () => {
      if (ws._pingInterval) clearInterval(ws._pingInterval);
      ws.close();
      setIsLockedByOther(false);
      setLockedByUsername('');
    };
  }, [imageId]);

  // 选项 C：端侧 ONNX Runtime Web 懒加载及推理引擎初始化
  const loadOrtSession = async () => {
    try {
      if (!window.ort) return;
      console.log("[ORT-Web] Initializing local fitted OBB session...");
      // 启用 WebGL 执行器实现 GPU 硬件加速
      const session = await window.ort.InferenceSession.create('/models/bbox_fitter.onnx', {
        executionProviders: ['webgl', 'wasm']
      });
      ortSessionRef.current = session;
      console.log("[ORT-Web] Local OBB fitting model loaded successfully.");
    } catch (err) {
      console.error("[ORT-Web] Failed to create inference session:", err);
    }
  };

  useEffect(() => {
    if (window.ort) {
      setOrtLoaded(true);
      loadOrtSession();
      return;
    }
    
    setOrtLoading(true);
    const script = document.createElement('script');
    script.src = 'https://cdn.jsdelivr.net/npm/onnxruntime-web/dist/ort.min.js';
    script.async = true;
    script.onload = () => {
      setOrtLoaded(true);
      setOrtLoading(false);
      loadOrtSession();
    };
    script.onerror = () => {
      console.error("[ORT-Web] Failed to load ort.js CDN resource.");
      setOrtLoading(false);
    };
    document.body.appendChild(script);
  }, []);

  // 执行端侧本地 WebGL 推理以拟合 BBox，零延迟响应
  const runOrtWebFitting = async () => {
    if (!window.ort || !ortSessionRef.current) {
      showToast("ORT-Web 引擎或端侧拟合模型尚未就绪", "warning");
      return;
    }
    if (!points || points.length === 0) {
      showToast("当前视口内无有效点云数据，无法进行拟合", "warning");
      return;
    }

    try {
      // 1. 特征核算：提取点云重心及包围盒边界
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
      
      // 2. 构造 10 维输入特征向量送入 ONNX 推理
      const inputData = new Float32Array([cx, cy, cz, dx, dy, dz, countRatio, varX, varY, varZ]);
      const tensorInput = new window.ort.Tensor('float32', inputData, [1, 10]);
      
      // 3. 执行推理预测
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
      
      showToast("⚡ ORT-Web 端侧本地 WebGL 目标拟合成功！", "success");
      
      // 协作广播通知
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({
          event: 'move_bbox',
          image_id: parseInt(imageId),
          box_pos: { x: predX, y: predY, z: predZ },
          box_size: { w: predW, h: predL, d: predH },
          box_yaw: predYaw,
          username: myUsername
        }));
      }
    } catch (err) {
      console.error("[ORT-Web] Local fitting inference error:", err);
      showToast(`端侧拟合失败: ${err.message}`, "error");
    }
  };

  // 选项 B：自适应局部 OBB 三维障碍物表面磁吸算法函数
  const calculateSnappedSizeAndPos = (axis, initSize, initPos, initYaw, delta) => {
    const snapThreshold = parseFloat(calibration.snap_threshold || 0.25);
    const cosY = Math.cos(initYaw);
    const sinY = Math.sin(initYaw);
    
    let defaultProj = 0;
    if (axis === 'handle_right' || axis === 'handle_left') {
      defaultProj = delta.dot(new THREE.Vector3(cosY, sinY, 0));
    } else if (axis === 'handle_front' || axis === 'handle_back') {
      defaultProj = delta.dot(new THREE.Vector3(-sinY, cosY, 0));
    } else if (axis === 'handle_top' || axis === 'handle_bottom') {
      defaultProj = delta.dot(new THREE.Vector3(0, 0, 1));
    }

    if (!points || points.length === 0) {
      return { proj: defaultProj, snapped: false };
    }

    const candidates = [];
    const sizeHalfW = initSize.w / 2;
    const sizeHalfH = initSize.h / 2;
    const sizeHalfD = initSize.d / 2;

    for (let i = 0; i < points.length; i++) {
      const pt = points[i];
      const dx = pt.x - initPos.x;
      const dy = pt.y - initPos.y;
      
      const localX = dx * cosY + dy * sinY;
      const localY = -dx * sinY + dy * cosY;
      const localZ = pt.z - initPos.z;

      // 判定是否落入当前表面的投影截面内
      if (axis === 'handle_right' || axis === 'handle_left') {
        if (Math.abs(localY) <= sizeHalfH + 0.15 && Math.abs(localZ) <= sizeHalfD + 0.15) {
          candidates.push(localX);
        }
      } else if (axis === 'handle_front' || axis === 'handle_back') {
        if (Math.abs(localX) <= sizeHalfW + 0.15 && Math.abs(localZ) <= sizeHalfD + 0.15) {
          candidates.push(localY);
        }
      } else if (axis === 'handle_top' || axis === 'handle_bottom') {
        if (Math.abs(localX) <= sizeHalfW + 0.15 && Math.abs(localY) <= sizeHalfH + 0.15) {
          candidates.push(localZ);
        }
      }
    }

    if (candidates.length === 0) {
      return { proj: defaultProj, snapped: false };
    }

    let targetEdge = 0;
    let found = false;

    if (axis === 'handle_right') {
      const expectedEdge = sizeHalfW + defaultProj;
      const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
      if (nearPoints.length > 0) {
        targetEdge = Math.max(...nearPoints);
        found = true;
      }
    } else if (axis === 'handle_left') {
      const expectedEdge = -sizeHalfW + defaultProj;
      const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
      if (nearPoints.length > 0) {
        targetEdge = Math.min(...nearPoints);
        found = true;
      }
    } else if (axis === 'handle_front') {
      const expectedEdge = sizeHalfH + defaultProj;
      const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
      if (nearPoints.length > 0) {
        targetEdge = Math.max(...nearPoints);
        found = true;
      }
    } else if (axis === 'handle_back') {
      const expectedEdge = -sizeHalfH + defaultProj;
      const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
      if (nearPoints.length > 0) {
        targetEdge = Math.min(...nearPoints);
        found = true;
      }
    } else if (axis === 'handle_top') {
      const expectedEdge = sizeHalfD + defaultProj;
      const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
      if (nearPoints.length > 0) {
        targetEdge = Math.max(...nearPoints);
        found = true;
      }
    } else if (axis === 'handle_bottom') {
      const expectedEdge = -sizeHalfD + defaultProj;
      const nearPoints = candidates.filter(val => Math.abs(val - expectedEdge) <= snapThreshold);
      if (nearPoints.length > 0) {
        targetEdge = Math.min(...nearPoints);
        found = true;
      }
    }

    if (found) {
      let snappedProj = defaultProj;
      if (axis === 'handle_right') snappedProj = targetEdge - sizeHalfW;
      else if (axis === 'handle_left') snappedProj = -sizeHalfW - targetEdge;
      else if (axis === 'handle_front') snappedProj = targetEdge - sizeHalfH;
      else if (axis === 'handle_back') snappedProj = -sizeHalfH - targetEdge;
      else if (axis === 'handle_top') snappedProj = targetEdge - sizeHalfD;
      else if (axis === 'handle_bottom') snappedProj = -sizeHalfD - targetEdge;

      return { proj: snappedProj, snapped: true };
    }

    return { proj: defaultProj, snapped: false };
  };

  // 1.5. 高性能对接后端直通滤波与体素下采样算子
  useEffect(() => {
    if (originalPoints.length === 0) return;
    
    let isCancelled = false;
    const fetchProcessedPoints = async () => {
      try {
        setIsProcessing(true);
        const res = await apiService.processLidarPoints(
          originalPoints,
          voxelSize,
          [xMin, xMax],
          [yMin, yMax],
          [zMin, zMax]
        );
        if (!isCancelled) {
          setPoints(res.points);
          const { groundIndices: indices, plane } = runRansacGroundSegmentation(res.points);
          setGroundIndices(indices);
          if (plane) setGroundPlane(plane);
        }
      } catch (err) {
        console.error("Lidar pointcloud processing failed:", err);
      } finally {
        if (!isCancelled) {
          setIsProcessing(false);
        }
      }
    };
    
    const delayDebounce = setTimeout(() => {
      fetchProcessedPoints();
    }, 200);

    return () => {
      isCancelled = true;
      clearTimeout(delayDebounce);
    };
  }, [originalPoints, voxelSize, xMin, xMax, yMin, yMax, zMin, zMax]);

  // 1.6. 级联八叉树 (Octree) 视锥裁剪 (Frustum Culling) 空间切片流式加载算子
  useEffect(() => {
    if (!imageId) return;
    
    let isCancelled = false;
    const fetchOctreeSlice = async () => {
      try {
        // 根据视角旋转 (rotX, rotY) 和视距 (distance) 动态换算当前的 3D 视锥包围盒
        const cosX = Math.cos(rotX);
        const sinX = Math.sin(rotX);
        const cosY = Math.cos(rotY);
        const sinY = Math.sin(rotY);
        
        // 计算相机世界坐标位置
        const camX = -distance * sinY * cosX;
        const camY = -distance * cosY * cosX;
        const camZ = -distance * sinX;
        
        // 动态根据视距构建自适应视锥包围盒极值
        const spanX = Math.max(3.0, distance * 0.8);
        // 三维视锥 AABB 逆映射计算逻辑
        const rx = (x, y, z, angle) => {
          const cos = Math.cos(angle);
          const sin = Math.sin(angle);
          return { x, y: y * cos - z * sin, z: y * sin + z * cos };
        };
        const rz = (x, y, z, angle) => {
          const cos = Math.cos(angle);
          const sin = Math.sin(angle);
          return { x: x * cos - y * sin, y: x * sin + y * cos, z };
        };

        const zNear = -distance + 1.0;
        const zFar = 20.0;
        
        const factorNear = zoom / (zNear + distance);
        const factorFar = zoom / (zFar + distance);
        
        const halfW = 400; // 假定视口半宽
        const halfH = 300; // 假定视口半高
        
        const camPts = [
          { x: -halfW / factorNear, y: halfH / factorNear, z: zNear },
          { x: halfW / factorNear, y: halfH / factorNear, z: zNear },
          { x: halfW / factorNear, y: -halfH / factorNear, z: zNear },
          { x: -halfW / factorNear, y: -halfH / factorNear, z: zNear },
          { x: -halfW / factorFar, y: halfH / factorFar, z: zFar },
          { x: halfW / factorFar, y: halfH / factorFar, z: zFar },
          { x: halfW / factorFar, y: -halfH / factorFar, z: zFar },
          { x: -halfW / factorFar, y: -halfH / factorFar, z: zFar }
        ];
        
        const worldPts = camPts.map(pt => {
          let p = rx(pt.x, pt.y, pt.z, -rotX);
          p = rz(p.x, p.y, p.z, -rotY);
          return p;
        });
        
        const xs = worldPts.map(p => p.x);
        const ys = worldPts.map(p => p.y);
        const zs = worldPts.map(p => p.z);
        
        const frustumMin = [Math.min(...xs), Math.min(...ys), Math.min(...zs)];
        const frustumMax = [Math.max(...xs), Math.max(...ys), Math.max(...zs)];
        
        setIsProcessing(true);
        // 调用八叉树流式裁剪 API
        const res = await apiService.getOctreeSlice(imageId, frustumMin, frustumMax);
        if (!isCancelled && res.points) {
          setPoints(res.points);
          const { groundIndices: indices, plane } = runRansacGroundSegmentation(res.points);
          setGroundIndices(indices);
          if (plane) setGroundPlane(plane);
        }
      } catch (err) {
        console.error("八叉树流式视锥裁剪检索失败:", err);
      } finally {
        if (!isCancelled) {
          setIsProcessing(false);
        }
      }
    };
    
    // 根据当前的 performanceMode 与实时渲染帧率 (FPS) 自适应动态换算视锥裁剪防抖时间
    let debounceDelay = 150; // 默认 150ms
    if (performanceMode) {
      debounceDelay = fpsRef.current < 25 ? 250 : 150;
    } else {
      if (fpsRef.current >= 45) {
        debounceDelay = 50;
      } else if (fpsRef.current >= 30) {
        debounceDelay = 100;
      } else {
        debounceDelay = 200;
      }
    }

    const debounceTimer = setTimeout(() => {
      fetchOctreeSlice();
    }, debounceDelay);
    
    return () => {
      isCancelled = true;
      clearTimeout(debounceTimer);
    };
  }, [imageId, rotX, rotY, distance]);

  // 1. 初始化 Three.js 场景基础架构 (单例常驻，防上下文重建)
  useEffect(() => {
    const canvas = glCanvasRef.current;
    if (!canvas) return;

    const w = canvas.clientWidth || 640;
    const h = canvas.clientHeight || 380;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(currentTheme === 'light' ? 0xf1f5f9 : 0x0b0f17);

    const camera = new THREE.PerspectiveCamera(45, w / h, 0.1, 1000);
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false });
    renderer.setSize(w, h, false);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

    threeRef.current.scene = scene;
    threeRef.current.camera = camera;
    threeRef.current.renderer = renderer;

    // 初始化三视图的 Renderer 与正交相机
    const bevCanvas = bevCanvasRef.current;
    const frontCanvas = frontCanvasRef.current;
    const sideCanvas = sideCanvasRef.current;
    let bevRenderer = null, frontRenderer = null, sideRenderer = null;
    let bevCamera = null, frontCamera = null, sideCamera = null;
    const orthoSize = 3.0;

    if (bevCanvas) {
      bevRenderer = new THREE.WebGLRenderer({ canvas: bevCanvas, antialias: true });
      bevRenderer.setSize(120, 120, false);
      bevCamera = new THREE.OrthographicCamera(-orthoSize, orthoSize, orthoSize, -orthoSize, 0.1, 100);
    }
    if (frontCanvas) {
      frontRenderer = new THREE.WebGLRenderer({ canvas: frontCanvas, antialias: true });
      frontRenderer.setSize(120, 120, false);
      frontCamera = new THREE.OrthographicCamera(-orthoSize, orthoSize, orthoSize, -orthoSize, 0.1, 100);
    }
    if (sideCanvas) {
      sideRenderer = new THREE.WebGLRenderer({ canvas: sideCanvas, antialias: true });
      sideRenderer.setSize(120, 120, false);
      sideCamera = new THREE.OrthographicCamera(-orthoSize, orthoSize, orthoSize, -orthoSize, 0.1, 100);
    }

    threeRef.current.bevRenderer = bevRenderer;
    threeRef.current.bevCamera = bevCamera;
    threeRef.current.frontRenderer = frontRenderer;
    threeRef.current.frontCamera = frontCamera;
    threeRef.current.sideRenderer = sideRenderer;
    threeRef.current.sideCamera = sideCamera;

    // 创建 3D 控制轴组 (X/Y/Z 平移与 Yaw 旋转)
    const gizmoGroup = new THREE.Group();
    
    // X轴平移手柄 (红)
    const xGeom = new THREE.CylinderGeometry(0.015, 0.015, 1.2, 8);
    xGeom.rotateZ(-Math.PI / 2);
    xGeom.translate(0.6, 0, 0);
    const xMat = new THREE.MeshBasicMaterial({ color: 0xff4444, depthTest: false, depthWrite: false });
    const xAxis = new THREE.Mesh(xGeom, xMat);
    xAxis.name = "gizmo_x";
    gizmoGroup.add(xAxis);

    // Y轴平移手柄 (绿)
    const yGeom = new THREE.CylinderGeometry(0.015, 0.015, 1.2, 8);
    yGeom.translate(0, 0.6, 0);
    const yMat = new THREE.MeshBasicMaterial({ color: 0x44ff44, depthTest: false, depthWrite: false });
    const yAxis = new THREE.Mesh(yGeom, yMat);
    yAxis.name = "gizmo_y";
    gizmoGroup.add(yAxis);

    // Z轴平移手柄 (蓝)
    const zGeom = new THREE.CylinderGeometry(0.015, 0.015, 1.2, 8);
    zGeom.rotateX(Math.PI / 2);
    zGeom.translate(0, 0, 0.6);
    const zMat = new THREE.MeshBasicMaterial({ color: 0x4444ff, depthTest: false, depthWrite: false });
    const zAxis = new THREE.Mesh(zGeom, zMat);
    zAxis.name = "gizmo_z";
    gizmoGroup.add(zAxis);

    // Yaw 旋转控制环 (紫)
    const yawGeom = new THREE.RingGeometry(0.75, 0.82, 32);
    const yawMat = new THREE.MeshBasicMaterial({ color: 0xd946ef, side: THREE.DoubleSide, depthTest: false, depthWrite: false });
    const yawAxis = new THREE.Mesh(yawGeom, yawMat);
    yawAxis.name = "gizmo_yaw";
    gizmoGroup.add(yawAxis);

    scene.add(gizmoGroup);
    threeRef.current.gizmo = gizmoGroup;

    // 创建真值 3D BBox 辅助线框
    const boxGeometry = new THREE.BoxGeometry(1, 1, 1);
    const edges = new THREE.EdgesGeometry(boxGeometry);
    const lineMaterial = new THREE.LineBasicMaterial({ color: 0x00f0ff, linewidth: 2 });
    const bboxLine = new THREE.LineSegments(edges, lineMaterial);
    scene.add(bboxLine);
    threeRef.current.bbox = bboxLine;

    // 偏航方向车头指向线 (bbox 本地坐标系)
    const arrowGeom = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0, 0),
      new THREE.Vector3(0, 1.5, 0)
    ]);
    const arrowMat = new THREE.LineBasicMaterial({ color: 0xff0055, linewidth: 3 });
    const arrowLine = new THREE.Line(arrowGeom, arrowMat);
    bboxLine.add(arrowLine);

    // 创建 AI 预测 3D BBox 线框
    const pEdges = new THREE.EdgesGeometry(boxGeometry);
    const pLineMaterial = new THREE.LineBasicMaterial({ color: 0xef4444, linewidth: 1.5 });
    const pBboxLine = new THREE.LineSegments(pEdges, pLineMaterial);
    pBboxLine.visible = false;
    scene.add(pBboxLine);
    threeRef.current.predictBox = pBboxLine;

    // 相机指示原点
    const camGeom = new THREE.SphereGeometry(0.08, 16, 16);
    const camMat = new THREE.MeshBasicMaterial({ color: 0x22d3ee });
    const camMesh = new THREE.Mesh(camGeom, camMat);
    scene.add(camMesh);
    threeRef.current.cameraIndicator = camMesh;

    // 创建 6 个表面的直接拉伸控制柄 (霓虹橙黄色微小立方体)
    const handleGeom = new THREE.BoxGeometry(0.06, 0.06, 0.06);
    const handleMat = new THREE.MeshBasicMaterial({ color: 0xff8800, depthTest: false, depthWrite: false });
    
    const handles = {};
    const handleNames = ['left', 'right', 'front', 'back', 'top', 'bottom'];
    handleNames.forEach(name => {
      const mesh = new THREE.Mesh(handleGeom, handleMat);
      mesh.name = `handle_${name}`;
      mesh.renderOrder = 1000;
      scene.add(mesh);
      handles[name] = mesh;
    });
    threeRef.current.handles = handles;

    // 创建卡尔曼运动模型 3D 预测轨迹线
    const pathGeom = new THREE.BufferGeometry();
    const pathMat = new THREE.LineDashedMaterial({
      color: 0xd946ef,
      dashSize: 0.15,
      gapSize: 0.15,
      linewidth: 2
    });
    const predictPathLine = new THREE.Line(pathGeom, pathMat);
    scene.add(predictPathLine);
    threeRef.current.predictPathLine = predictPathLine;

    // 创建卡尔曼预测散点群（升级为半透明、尺寸随 R_k 膨胀的未来推演热力通道）
    const pathPointsGroup = new THREE.Group();
    const ptGeom = new THREE.SphereGeometry(1.0, 32, 32); // 基础半径设为 1.0，配合 scale 精确匹配 R_k 物理尺寸
    const ptMat = new THREE.ShaderMaterial({
      vertexShader: `
        varying vec3 vNormal;
        varying vec3 vViewPosition;
        void main() {
          vNormal = normalize(normalMatrix * normal);
          vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
          vViewPosition = -mvPosition.xyz;
          gl_Position = projectionMatrix * mvPosition;
        }
      `,
      fragmentShader: `
        varying vec3 vNormal;
        varying vec3 vViewPosition;
        void main() {
          vec3 normal = normalize(vNormal);
          vec3 viewDir = normalize(vViewPosition);
          // 菲涅尔边缘发光公式
          float intensity = pow(1.0 - abs(dot(normal, viewDir)), 2.0);
          // 荧光品红到荧光青绿渐变
          vec3 glowColor = mix(vec3(0.85, 0.1, 0.95), vec3(0.0, 0.95, 1.0), intensity);
          gl_FragColor = vec4(glowColor, intensity * 0.45);
        }
      `,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending
    });
    const maxPredSteps = 15;
    const predSpheres = [];
    for (let i = 0; i < maxPredSteps; i++) {
      const sp = new THREE.Mesh(ptGeom, ptMat);
      sp.visible = false;
      pathPointsGroup.add(sp);
      predSpheres.push(sp);
    }
    scene.add(pathPointsGroup);
    threeRef.current.predSpheres = predSpheres;

    const handleResize = () => {
      const w_new = canvas.clientWidth;
      const h_new = canvas.clientHeight;
      camera.aspect = w_new / h_new;
      camera.updateProjectionMatrix();
      renderer.setSize(w_new, h_new, false);
    };
    window.addEventListener('resize', handleResize);

    return () => {
      window.removeEventListener('resize', handleResize);
      scene.clear();
      renderer.dispose();
      if (bevRenderer) bevRenderer.dispose();
      if (frontRenderer) frontRenderer.dispose();
      if (sideRenderer) sideRenderer.dispose();
      xGeom.dispose();
      xMat.dispose();
      yGeom.dispose();
      yMat.dispose();
      zGeom.dispose();
      zMat.dispose();
      yawGeom.dispose();
      yawMat.dispose();
      boxGeometry.dispose();
      edges.dispose();
      lineMaterial.dispose();
      arrowGeom.dispose();
      arrowMat.dispose();
      pEdges.dispose();
      pLineMaterial.dispose();
      camGeom.dispose();
      camMat.dispose();
      handleGeom.dispose();
      handleMat.dispose();
      pathGeom.dispose();
      pathMat.dispose();
      ptGeom.dispose();
      ptMat.dispose();
    };
  }, []);

  // 2. 动态同步点云数据到 Three.js 并做冷光着色与自适应抽稀
  useEffect(() => {
    const scene = threeRef.current.scene;
    if (!scene) return;

    if (threeRef.current.points) {
      scene.remove(threeRef.current.points);
      threeRef.current.points.geometry.dispose();
      threeRef.current.points.material.dispose();
      threeRef.current.points = null;
    }

    const renderPts = points.filter((pt, idx) => {
      if (hideGround && groundIndices.has(idx)) return false;
      if (pt.intensity !== undefined && pt.intensity < minIntensity) return false;
      return true;
    });

    if (renderPts.length === 0) return;

    // 点云 LOD 抽稀步长换算
    let lodStep = 1;
    const basePtsLimit = isSmoothMode ? 3500 : (performanceMode ? 5000 : 15000);
    if (renderPts.length > basePtsLimit) {
      lodStep = Math.ceil(renderPts.length / basePtsLimit);
    }
    if (distance > 7.0) {
      lodStep = Math.max(lodStep, isSmoothMode ? 5 : (performanceMode ? 4 : 2));
    }

    const lodRenderPts = lodStep === 1 
      ? renderPts 
      : renderPts.filter((_, idx) => idx % lodStep === 0);

    const positions = [];
    const colors = [];

    lodRenderPts.forEach(pt => {
      positions.push(pt.x, pt.y, pt.z);
      
      const color = new THREE.Color();
      if (colorMode === 'depth') {
        const dist = Math.hypot(pt.x, pt.y, pt.z);
        const t = Math.min(1.0, Math.max(0.0, (dist - 0.5) / 5.5));
        color.lerpColors(new THREE.Color(0.0, 0.95, 1.0), new THREE.Color(0.68, 0.0, 1.0), t);
      } else {
        if (pt.z > 0.0) {
          color.setRGB(0.96, 0.26, 0.26);
        } else if (pt.z > -0.8) {
          color.setRGB(0.98, 0.8, 0.08);
        } else if (pt.z > -1.4) {
          color.setRGB(0.13, 0.85, 0.35);
        } else {
          color.setRGB(0.0, 0.75, 0.95);
        }
      }
      colors.push(color.r, color.g, color.b);
    });

    const intensities = lodRenderPts.map(pt => pt.intensity !== undefined ? pt.intensity : 1.0);

    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
    geometry.setAttribute('intensity', new THREE.Float32BufferAttribute(intensities, 1));

    const colorModeVal = colorMode === 'depth' ? 0 : (colorMode === 'height' ? 1 : 2);
    
    // 采用自定义 ShaderMaterial，完美实现自适应大小、荧光圆形发光与强度模式，绝对禁止硬编码
    const material = new THREE.ShaderMaterial({
      vertexShader: `
        attribute float intensity;
        varying float vIntensity;
        varying float vHeightVal;
        varying float vDepth;
        uniform float uSize;
        uniform float uIntensitySizeScale;
        void main() {
            vIntensity = intensity;
            vHeightVal = position.z;
            vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
            vDepth = -mvPosition.z;
            gl_Position = projectionMatrix * mvPosition;
            // 粒子近大远小，并且根据反射率强度自适应调整大小
            gl_PointSize = uSize * (350.0 / -mvPosition.z) * (1.0 + intensity * uIntensitySizeScale);
            gl_PointSize = clamp(gl_PointSize, 1.5, 12.0);
        }
      `,
      fragmentShader: `
        precision mediump float;
        varying float vIntensity;
        varying float vHeightVal;
        varying float vDepth;
        uniform int uColorMode; // 0: depth, 1: height, 2: intensity
        uniform float uIntensityBlend;
        void main() {
            float distToCenter = length(gl_PointCoord - vec2(0.5));
            if (distToCenter > 0.5) discard;
            float alpha = (1.0 - distToCenter * 2.0) * 0.9;
            
            vec3 color;
            if (uColorMode == 0) {
                float t = clamp((vDepth - 0.5) / 8.0, 0.0, 1.0);
                color = mix(vec3(0.0, 0.95, 1.0), vec3(0.68, 0.0, 1.0), t);
            } else if (uColorMode == 1) {
                if (vHeightVal > 0.0) {
                    color = vec3(0.96, 0.26, 0.26);
                } else if (vHeightVal > -0.8) {
                    color = vec3(0.98, 0.8, 0.08);
                } else if (vHeightVal > -1.4) {
                    color = vec3(0.13, 0.85, 0.35);
                } else {
                    color = vec3(0.0, 0.75, 0.95);
                }
            } else {
                if (vIntensity < 0.3) {
                    color = mix(vec3(0.0, 0.75, 0.95), vec3(0.0, 0.95, 1.0), vIntensity / 0.3);
                } else if (vIntensity < 0.7) {
                    color = mix(vec3(0.0, 0.95, 1.0), vec3(0.98, 0.8, 0.08), (vIntensity - 0.3) / 0.4);
                } else {
                    color = mix(vec3(0.98, 0.8, 0.08), vec3(0.96, 0.26, 0.26), (vIntensity - 0.7) / 0.3);
                }
            }
            
            // 混合逻辑：利用 uIntensityBlend 将反射率通道特征与深度/高度叠加融合
            vec3 intensityColor;
            if (vIntensity < 0.5) {
                intensityColor = mix(vec3(0.05, 0.05, 0.25), vec3(0.0, 0.95, 1.0), vIntensity * 2.0);
            } else {
                intensityColor = mix(vec3(0.0, 0.95, 1.0), vec3(0.96, 0.26, 0.26), (vIntensity - 0.5) * 2.0);
            }
            
            color = mix(color, intensityColor, uIntensityBlend);
            gl_FragColor = vec4(color, alpha * (0.3 + vIntensity * 0.7));
        }
      `,
      uniforms: {
        uSize: { value: performanceMode ? 0.06 : 0.08 },
        uColorMode: { value: colorModeVal },
        uIntensitySizeScale: { value: intensitySizeScale },
        uIntensityBlend: { value: intensityBlend }
      },
      transparent: true,
      depthWrite: false
    });

    const pointsMesh = new THREE.Points(geometry, material);
    scene.add(pointsMesh);
    threeRef.current.points = pointsMesh;
  }, [points, hideGround, colorMode, isSmoothMode, performanceMode, distance, minIntensity, intensitySizeScale, intensityBlend]);

  // 3. 高频渲染循环与状态机属性动态关联 (包含 FPS 监听)
  useEffect(() => {
    const scene = threeRef.current.scene;
    const camera = threeRef.current.camera;
    const renderer = threeRef.current.renderer;
    if (!scene || !camera || !renderer) return;

    // 计算 FPS 并触发自适应模式
    const renderTime = performance.now();
    const elapsed = renderTime - lastRenderTimeRef.current;
    lastRenderTimeRef.current = renderTime;
    let instantFps = 60;
    if (elapsed > 0 && elapsed < 200) {
      instantFps = 1000 / elapsed;
      fpsRef.current = fpsRef.current * 0.85 + instantFps * 0.15;
    }

    if (instantFps < 30) {
      lowFpsCountRef.current += 1;
      highFpsCountRef.current = 0;
      if (lowFpsCountRef.current >= 8 && !isSmoothMode) {
        setIsSmoothMode(true);
        showToast("⚠️ 监测到运行帧率偏低，已自动激活流畅模式 (降低点云密度)", "warning");
      }
    } else {
      highFpsCountRef.current += 1;
      lowFpsCountRef.current = 0;
      if (highFpsCountRef.current >= 40 && isSmoothMode && instantFps > 45) {
        setIsSmoothMode(false);
        showToast("✓ 运行帧率恢复稳定，自动返回高精点云画质", "success");
      }
    }
    lastSmoothModeRef.current = isSmoothMode;

    // 更新透视相机位置
    const cosX = Math.cos(rotX);
    const sinX = Math.sin(rotX);
    const cosY = Math.cos(rotY);
    const sinY = Math.sin(rotY);
    camera.position.x = -distance * sinY * cosX;
    camera.position.y = -distance * cosY * cosX;
    camera.position.z = -distance * sinX;
    camera.lookAt(0, 0, -0.5);

    // 同步真值 BBox 的平移、缩放与偏航旋转
    const bbox = threeRef.current.bbox;
    if (bbox) {
      bbox.position.set(smoothBoxPos.x, smoothBoxPos.y, smoothBoxPos.z);
      bbox.scale.set(smoothBoxSize.w, smoothBoxSize.h, smoothBoxSize.d);
      bbox.rotation.z = smoothBoxYaw;
    }

    // 同步 AI 预测框的平移、缩放与偏航旋转
    const pBox = threeRef.current.predictBox;
    if (pBox) {
      if (predBox) {
        pBox.visible = true;
        pBox.position.set(predBox.box_pos.x, predBox.box_pos.y, predBox.box_pos.z);
        pBox.scale.set(predBox.box_size.w, predBox.box_size.h, predBox.box_size.d);
        pBox.rotation.z = predBox.box_yaw;
      } else {
        pBox.visible = false;
      }
    }

    // 更新外参相机原点指示
    const camIndicator = threeRef.current.cameraIndicator;
    if (camIndicator && calibration) {
      const { T, pitch } = calibration;
      const radP = pitch * Math.PI / 180;
      const cosP = Math.cos(radP);
      const sinP = Math.sin(radP);
      
      const xl = -T.x;
      const yl = -T.z * cosP + T.y * sinP;
      const zl = T.y * cosP + T.z * sinP;
      
      camIndicator.position.set(xl, yl, zl);
    }

    // 同步控制轴 Gizmo 的平移与旋转
    const gizmo = threeRef.current.gizmo;
    if (gizmo) {
      gizmo.position.set(smoothBoxPos.x, smoothBoxPos.y, smoothBoxPos.z);
      gizmo.rotation.z = smoothBoxYaw;
    }

    // 同步直接拉伸控制柄 handles 的世界位置
    const hList = threeRef.current.handles;
    if (hList && hList.left) {
      const px = smoothBoxPos.x;
      const py = smoothBoxPos.y;
      const pz = smoothBoxPos.z;
      
      const W2 = smoothBoxSize.w / 2;
      const L2 = smoothBoxSize.h / 2;
      const H2 = smoothBoxSize.d / 2;
      
      const cosY = Math.cos(smoothBoxYaw);
      const sinY = Math.sin(smoothBoxYaw);
      
      hList.right.position.set(px + W2 * cosY, py + W2 * sinY, pz);
      hList.left.position.set(px - W2 * cosY, py - W2 * sinY, pz);
      hList.front.position.set(px + L2 * -sinY, py + L2 * cosY, pz);
      hList.back.position.set(px - L2 * -sinY, py - L2 * cosY, pz);
      hList.top.position.set(px, py, pz + H2);
      hList.bottom.position.set(px, py, pz - H2);
    }

    // 更新 3D 卡尔曼轨迹线与散点小球（基于膨胀不确定度 scale 缩放）
    const pathPoints = calculatePredictedPath();
    const linePoints = [new THREE.Vector3(boxPos.x, boxPos.y, boxPos.z)];
    const spheres = threeRef.current.predSpheres;
    if (spheres) {
      spheres.forEach(sp => { sp.visible = false; });
      pathPoints.forEach((pt, idx) => {
        const v = new THREE.Vector3(pt.x, pt.y, pt.z);
        linePoints.push(v);
        if (idx < spheres.length) {
          spheres[idx].position.copy(v);
          const r = pt.R_k || 0.15;
          spheres[idx].scale.set(r, r, r);
          spheres[idx].visible = true;
        }
      });
    }
    const pPathLine = threeRef.current.predictPathLine;
    if (pPathLine) {
      pPathLine.geometry.setFromPoints(linePoints);
      pPathLine.computeLineDistances();
    }

    // 同步三视图相机位置与朝向，并物理触发多视口 WebGL 渲染
    const bevRenderer = threeRef.current.bevRenderer;
    const bevCamera = threeRef.current.bevCamera;
    const frontRenderer = threeRef.current.frontRenderer;
    const frontCamera = threeRef.current.frontCamera;
    const sideRenderer = threeRef.current.sideRenderer;
    const sideCamera = threeRef.current.sideCamera;
    
    const bx = smoothBoxPos.x;
    const by = smoothBoxPos.y;
    const bz = smoothBoxPos.z;
    
    if (bevCamera) {
      bevCamera.position.set(bx, by, bz + 10);
      bevCamera.lookAt(bx, by, bz);
      bevCamera.up.set(0, 1, 0);
      bevCamera.updateProjectionMatrix();
    }
    if (frontCamera) {
      frontCamera.position.set(bx, by - 10, bz);
      frontCamera.lookAt(bx, by, bz);
      frontCamera.up.set(0, 0, 1);
      frontCamera.updateProjectionMatrix();
    }
    if (sideCamera) {
      sideCamera.position.set(bx + 10, by, bz);
      sideCamera.lookAt(bx, by, bz);
      sideCamera.up.set(0, 0, 1);
      sideCamera.updateProjectionMatrix();
    }

    // 执行渲染
    renderer.render(scene, camera);
    if (bevRenderer && bevCamera) bevRenderer.render(scene, bevCamera);
    if (frontRenderer && frontCamera) frontRenderer.render(scene, frontCamera);
    if (sideRenderer && sideCamera) sideRenderer.render(scene, sideCamera);
  }, [rotX, rotY, distance, smoothBoxPos, smoothBoxSize, smoothBoxYaw, predBox, calibration, isSmoothMode]);

  // 2D Overlay 已平滑重构合并至 WebGL 3D 渲染，保持高性能

  // ⚡ 下游 PointPillars 感知模型前向推理与高精 3D IoU 计算方法
  const runDownstreamInference = async () => {
    if (!imageId) {
      showToast("无有效的当前帧图片ID，无法启动推理", "warning");
      return;
    }
    try {
      setModelLoading(true);
      showToast("正在请求下游 PointPillars 感知模型前向推理预测...", "info");
      
      const res = await apiService.predictOnnx(imageId);
      if (res.status === 'success' && res.predictions && res.predictions.length > 0) {
        const pred = res.predictions[0];
        setPredBox(pred);
        
        // 调用高精 3D IoU 几何计算接口
        const currentBox = {
          pos: boxPos,
          size: boxSize,
          yaw: boxYaw
        };
        const predictBox = {
          pos: pred.box_pos,
          size: pred.box_size,
          yaw: pred.box_yaw
        };
        
        const iouRes = await apiService.calculate3DIou(currentBox, predictBox);
        if (iouRes.status === 'success') {
          setIou3D(iouRes.iou);
        }
        
        setShowDownstreamPanel(true);
        showToast(`✓ 前向推理成功！检测到目标，3D IoU 对比已同步完成。`, "success");
      } else {
        setPredBox(null);
        setIou3D(0.0);
        showToast("模型前向推理未检出任何有效障碍物。", "warning");
      }
    } catch (err) {
      showToast(`下游推理比对失败: ${err.message}`, "error");
    } finally {
      setModelLoading(false);
    }
  };

  // 4. 鼠标拖拽改变视角逻辑
  const handlePointerDownGeneric = (e, viewType) => {
    // 拦截对已被他人占用的细粒度实体锁的越权操作
    if (lockedBBoxes['default_box'] && lockedBBoxes['default_box'] !== myUsername) {
      showToast(`⚠️ 抱歉，当前 3D 边界框已被标注员 ${lockedBBoxes['default_box']} 锁定，您无法进行编辑。`, "warning");
      e.stopPropagation();
      return;
    }
    if (isLockedByOther) {
      showToast(`⚠️ 抱歉，当前帧已被标注员 ${lockedByUsername} 锁定，您无法进行编辑。`, "warning");
      e.stopPropagation();
      return;
    }

    const canvas = e.currentTarget;
    if (!canvas) return;

    const rect = canvas.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    const y = -((e.clientY - rect.top) / rect.height) * 2 + 1;

    let camera;
    if (viewType === 'main') {
      camera = threeRef.current.camera;
    } else if (viewType === 'bev') {
      camera = threeRef.current.bevCamera;
    } else if (viewType === 'front') {
      camera = threeRef.current.frontCamera;
    } else if (viewType === 'side') {
      camera = threeRef.current.sideCamera;
    }

    const scene = threeRef.current.scene;
    const gizmo = threeRef.current.gizmo;
    const bbox = threeRef.current.bbox;

    if (!camera || !scene) return;

    const raycaster = threeRef.current.raycaster;
    const mouse = threeRef.current.mouse;
    mouse.set(x, y);
    raycaster.setFromCamera(mouse, camera);

    const rayHits = [];
    if (gizmo) {
      const intersectsGizmo = raycaster.intersectObjects(gizmo.children, true);
      rayHits.push(...intersectsGizmo);
    }
    const handlesObj = threeRef.current.handles;
    if (handlesObj) {
      const handleMeshes = Object.values(handlesObj);
      const intersectsHandles = raycaster.intersectObjects(handleMeshes, true);
      rayHits.push(...intersectsHandles);
    }

    rayHits.sort((a, b) => a.distance - b.distance);

    if (rayHits.length > 0) {
      const hitObj = rayHits[0].object;
      const hitName = hitObj.name;
      threeRef.current.selectedAxis = hitName;
      threeRef.current.activeViewType = viewType;
      
      const normal = new THREE.Vector3();
      camera.getWorldDirection(normal);
      normal.negate();
      
      threeRef.current.dragPlane.setFromNormalAndCoplanarPoint(normal, bbox.position);
      raycaster.ray.intersectPlane(threeRef.current.dragPlane, threeRef.current.dragOffset);
      
      threeRef.current.initialBoxPos = { ...boxPos };
      threeRef.current.initialBoxSize = { ...boxSize };
      threeRef.current.initialBoxYaw = boxYaw;
      
      // 广播实体级锁定事件抢占分布式租约锁
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({
          event: 'lock_bbox_entity',
          image_id: parseInt(imageId),
          box_id: 'default_box',
          username: myUsername
        }));
      }

      e.stopPropagation();
      return;
    }

    if (viewType !== 'main') {
      // 计算拖拽投影交点
      const normal = new THREE.Vector3();
      camera.getWorldDirection(normal);
      normal.negate();
      threeRef.current.dragPlane.setFromNormalAndCoplanarPoint(normal, bbox.position);
      
      const intersection = new THREE.Vector3();
      raycaster.ray.intersectPlane(threeRef.current.dragPlane, intersection);
      
      // 转换到 BBox 的局部 coordinates 进行自适应边缘探测
      const dx = intersection.x - boxPos.x;
      const dy = intersection.y - boxPos.y;
      const dz = intersection.z - boxPos.z;
      
      const cosY = Math.cos(boxYaw);
      const sinY = Math.sin(boxYaw);
      
      const localX = dx * cosY + dy * sinY;
      const localY = -dx * sinY + dy * cosY;
      const localZ = dz;
      
      const halfW = boxSize.w / 2;
      const halfH = boxSize.h / 2;
      const halfD = boxSize.d / 2;
      
      let detectedAxis = 'translate_bbox';
      const edgeThreshold = 0.35; // 边缘敏感度门限 (单位: 米)
      
      if (viewType === 'bev') {
        const distRight = Math.abs(localX - halfW);
        const distLeft = Math.abs(localX + halfW);
        const distFront = Math.abs(localY - halfH);
        const distBack = Math.abs(localY + halfH);
        
        const minDist = Math.min(distRight, distLeft, distFront, distBack);
        if (minDist < edgeThreshold) {
          if (minDist === distRight) detectedAxis = 'handle_right';
          else if (minDist === distLeft) detectedAxis = 'handle_left';
          else if (minDist === distFront) detectedAxis = 'handle_front';
          else if (minDist === distBack) detectedAxis = 'handle_back';
        }
      } else if (viewType === 'front') {
        const distRight = Math.abs(localX - halfW);
        const distLeft = Math.abs(localX + halfW);
        const distTop = Math.abs(localZ - halfD);
        const distBottom = Math.abs(localZ + halfD);
        
        const minDist = Math.min(distRight, distLeft, distTop, distBottom);
        if (minDist < edgeThreshold) {
          if (minDist === distRight) detectedAxis = 'handle_right';
          else if (minDist === distLeft) detectedAxis = 'handle_left';
          else if (minDist === distTop) detectedAxis = 'handle_top';
          else if (minDist === distBottom) detectedAxis = 'handle_bottom';
        }
      } else if (viewType === 'side') {
        const distFront = Math.abs(localY - halfH);
        const distBack = Math.abs(localY + halfH);
        const distTop = Math.abs(localZ - halfD);
        const distBottom = Math.abs(localZ + halfD);
        
        const minDist = Math.min(distFront, distBack, distTop, distBottom);
        if (minDist < edgeThreshold) {
          if (minDist === distFront) detectedAxis = 'handle_front';
          else if (minDist === distBack) detectedAxis = 'handle_back';
          else if (minDist === distTop) detectedAxis = 'handle_top';
          else if (minDist === distBottom) detectedAxis = 'handle_bottom';
        }
      }
      
      threeRef.current.selectedAxis = detectedAxis;
      threeRef.current.activeViewType = viewType;
      threeRef.current.dragOffset.copy(intersection);
      
      threeRef.current.initialBoxPos = { ...boxPos };
      threeRef.current.initialBoxSize = { ...boxSize };
      threeRef.current.initialBoxYaw = boxYaw;
      
      // 广播实体级锁定事件抢占分布式租约锁
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({
          event: 'lock_bbox_entity',
          image_id: parseInt(imageId),
          box_id: 'default_box',
          username: myUsername
        }));
      }

      e.stopPropagation();
      return;
    }

    if (bbox) {
      const intersects = raycaster.intersectObject(bbox, true);
      if (intersects.length > 0) {
        showToast("🎯 选中 3D 边界框，可使用 X/Y/Z 及 Yaw 环形控制轴进行三维校准", "info");
        e.stopPropagation();
        return;
      }
    }

    setIsDragging(true);
    dragStart.current = { x: e.clientX, y: e.clientY };
  };

  const handlePointerDown = (e) => handlePointerDownGeneric(e, 'main');

  const handlePointerMoveGeneric = (e, viewType) => {
    const canvas = e.currentTarget;
    if (!canvas) return;

    const rect = canvas.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    const y = -((e.clientY - rect.top) / rect.height) * 2 + 1;

    const activeView = threeRef.current.activeViewType || viewType;
    let camera;
    if (activeView === 'main') {
      camera = threeRef.current.camera;
    } else if (activeView === 'bev') {
      camera = threeRef.current.bevCamera;
    } else if (activeView === 'front') {
      camera = threeRef.current.frontCamera;
    } else if (activeView === 'side') {
      camera = threeRef.current.sideCamera;
    }

    if (!camera) return;

    const raycaster = threeRef.current.raycaster;
    const mouse = threeRef.current.mouse;
    mouse.set(x, y);
    
    const axis = threeRef.current.selectedAxis;
    if (axis) {
      raycaster.setFromCamera(mouse, camera);
      const intersection = threeRef.current.intersection;
      
      if (raycaster.ray.intersectPlane(threeRef.current.dragPlane, intersection)) {
        const delta = intersection.clone().sub(threeRef.current.dragOffset);
        const initPos = threeRef.current.initialBoxPos;
        const initYaw = threeRef.current.initialBoxYaw;
        
        let nextPos = { ...boxPos };
        let nextSize = { ...boxSize };
        let nextYaw = boxYaw;
        
        if (axis === 'translate_bbox') {
          // 直接平移整个 BBox (应用于三视图未点中 Gizmo)
          if (activeView === 'bev') {
            nextPos.x = initPos.x + delta.x;
            nextPos.y = initPos.y + delta.y;
          } else if (activeView === 'front') {
            nextPos.x = initPos.x + delta.x;
            nextPos.z = initPos.z + delta.z;
          } else if (activeView === 'side') {
            nextPos.y = initPos.y + delta.y;
            nextPos.z = initPos.z + delta.z;
          }
        } else if (axis === 'gizmo_x') {
          nextPos.x = initPos.x + delta.x;
        } else if (axis === 'gizmo_y') {
          nextPos.y = initPos.y + delta.y;
        } else if (axis === 'gizmo_z') {
          nextPos.z = initPos.z + delta.z;
        } else if (axis === 'gizmo_yaw') {
          const centerScreen = new THREE.Vector3(initPos.x, initPos.y, initPos.z).project(camera);
          const mouseAngle = Math.atan2(y - centerScreen.y, x - centerScreen.x);
          if (threeRef.current.initialMouseAngle === null) {
            threeRef.current.initialMouseAngle = mouseAngle;
          } else {
            const angleDelta = mouseAngle - threeRef.current.initialMouseAngle;
            nextYaw = initYaw + angleDelta;
          }
        } else if (axis.startsWith('handle_')) {
          const initSize = threeRef.current.initialBoxSize;
          const cosY = Math.cos(initYaw);
          const sinY = Math.sin(initYaw);
          
          // 调用局部 OBB 坐标系磁吸计算，绝对禁止任何阀值硬编码
          const snapRes = calculateSnappedSizeAndPos(axis, initSize, initPos, initYaw, delta);
          const proj = snapRes.proj;
          
          if (axis === 'handle_right') {
            nextSize.w = Math.max(0.1, initSize.w + proj);
            const actualProj = nextSize.w - initSize.w;
            nextPos.x = initPos.x + (actualProj / 2) * cosY;
            nextPos.y = initPos.y + (actualProj / 2) * sinY;
          } else if (axis === 'handle_left') {
            nextSize.w = Math.max(0.1, initSize.w - proj);
            const actualProj = initSize.w - nextSize.w;
            nextPos.x = initPos.x + (actualProj / 2) * cosY;
            nextPos.y = initPos.y + (actualProj / 2) * sinY;
          } else if (axis === 'handle_front') {
            nextSize.h = Math.max(0.1, initSize.h + proj);
            const actualProj = nextSize.h - initSize.h;
            nextPos.x = initPos.x + (actualProj / 2) * (-sinY);
            nextPos.y = initPos.y + (actualProj / 2) * cosY;
          } else if (axis === 'handle_back') {
            nextSize.h = Math.max(0.1, initSize.h - proj);
            const actualProj = initSize.h - nextSize.h;
            nextPos.x = initPos.x + (actualProj / 2) * (-sinY);
            nextPos.y = initPos.y + (actualProj / 2) * cosY;
          } else if (axis === 'handle_top') {
            nextSize.d = Math.max(0.1, initSize.d + proj);
            const actualProj = nextSize.d - initSize.d;
            nextPos.z = initPos.z + actualProj / 2;
          } else if (axis === 'handle_bottom') {
            nextSize.d = Math.max(0.1, initSize.d - proj);
            const actualProj = initSize.d - nextSize.d;
            nextPos.z = initPos.z + actualProj / 2;
          }
        }

        setBoxPos(nextPos);
        setBoxSize(nextSize);
        setBoxYaw(nextYaw);

        // 协作广播同步
        if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.send(JSON.stringify({
            event: 'move_bbox',
            image_id: parseInt(imageId),
            box_pos: nextPos,
            box_size: nextSize,
            box_yaw: nextYaw,
            username: myUsername
          }));
        }
      }
      e.stopPropagation();
      return;
    }

    if (viewType === 'main' && isDragging) {
      const dx = e.clientX - dragStart.current.x;
      const dy = e.clientY - dragStart.current.y;
      
      setRotY(prev => prev - dx * 0.007);
      setRotX(prev => Math.max(-Math.PI / 2 + 0.1, Math.min(Math.PI / 2 - 0.1, prev - dy * 0.007)));
      
      dragStart.current = { x: e.clientX, y: e.clientY };
    }
  };

  const handlePointerMove = (e) => handlePointerMoveGeneric(e, 'main');

  const handlePointerUp = async () => {
    setIsDragging(false);
    
    // 如果刚才有选中的控制轴，且拖拽结束，触发卡尔曼滤波双向反馈校准
    const axis = threeRef.current.selectedAxis;
    if (axis && (axis.startsWith('gizmo_') || axis.startsWith('handle_') || axis === 'translate_bbox')) {
      try {
        const now = Date.now() / 1000;
        const speed = Math.hypot(velocityLong, velocityLat);
        const cosY = Math.cos(boxYaw);
        const sinY = Math.sin(boxYaw);
        
        // 构造时序状态以对齐后端的 TemporalAligner
        const history = [
          {
            timestamp: now - 0.5,
            x: boxPos.x - speed * 0.5 * cosY,
            y: boxPos.y - speed * 0.5 * sinY,
            z: boxPos.z,
            yaw: boxYaw
          },
          {
            timestamp: now,
            x: boxPos.x,
            y: boxPos.y,
            z: boxPos.z,
            yaw: boxYaw
          }
        ];
        
        const res = await apiService.feedbackCalibrate(history, now, [boxPos.x, boxPos.y, boxPos.z]);
        if (res && res.result) {
          const rx = res.result.vx;
          const ry = res.result.vy;
          const ax = res.result.ax || 0;
          const ay = res.result.ay || 0;
          
          // 逆投影状态至车身坐标系滑块参数
          const vLong = rx * cosY + ry * sinY;
          const vLat = -rx * sinY + ry * cosY;
          const aLong = ax * cosY + ay * sinY;
          
          setVelocityLong(vLong);
          setVelocityLat(vLat);
          setAccelerationLong(aLong);
          
          showToast("🎯 卡尔曼时序外推轨迹已与当前几何校准闭环对齐！", "success");
        }
      } catch (err) {
        console.error("卡尔曼反馈校准调用失败:", err);
      }
    }
    
    // 广播解除细粒度实体协作锁定
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        event: 'unlock_bbox_entity',
        image_id: parseInt(imageId),
        box_id: 'default_box',
        username: myUsername
      }));
    }

    threeRef.current.selectedAxis = null;
    threeRef.current.activeViewType = null;
    threeRef.current.initialMouseAngle = null;
  };

  const handleWheel = (e) => {
    e.preventDefault();
    setDistance(prev => Math.max(1.5, Math.min(25.0, prev + e.deltaY * 0.01)));
  };

  // 选项 B：跨模态 3D 立体标注数据真实物理落盘保存
  const handleSave3DBox = async () => {
    if (!imageId) {
      showToast("未检测到有效的图片行ID，无法执行持久化写入", "warning");
      return;
    }
    try {
      await apiService.saveLidarAnnotation(imageId, "car", boxPos, boxSize, boxYaw);
      showToast("🛸 跨模态 3D 立体边界框数据已成功持久化存盘！", "success");
    } catch (err) {
      showToast(`3D 标注物理存盘失败: ${err.message}`, "error");
    }
  };

  // 选项 A：相机-雷达联合标定参数一键保存同步
  const handleSaveCalibrationSettings = async () => {
    try {
      setIsSavingCalibration(true);
      await apiService.saveCalibrationSettings(calibration);
      showToast("🎯 相机-雷达联合对齐标定参数已成功写入云端 config.yaml！", "success");
    } catch (err) {
      showToast(`标定参数同步失败: ${err.message}`, "error");
    } finally {
      setIsSavingCalibration(false);
    }
  };

  // 5. 键盘微调 3D 边界框 (W/S/A/D/Q/E) 逻辑
  useEffect(() => {
    const handleKeyDown = (e) => {
      const keys = ['KeyW', 'KeyS', 'KeyA', 'KeyD', 'KeyQ', 'KeyE', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'];
      if (keys.includes(e.code)) {
        e.preventDefault();
      }
      
      const step = 0.05;
      if (e.code === 'KeyW') { 
        setBoxPos(p => ({ ...p, y: p.y + step }));
      } else if (e.code === 'KeyS') { 
        setBoxPos(p => ({ ...p, y: p.y - step }));
      } else if (e.code === 'KeyA') { 
        setBoxPos(p => ({ ...p, x: p.x - step }));
      } else if (e.code === 'KeyD') { 
        setBoxPos(p => ({ ...p, x: p.x + step }));
      } else if (e.code === 'KeyQ') { 
        setBoxYaw(y => y + 0.05);
      } else if (e.code === 'KeyE') { 
        setBoxYaw(y => y - 0.05);
      } else if (e.code === 'ArrowUp') { 
        setBoxPos(p => ({ ...p, z: p.z + step }));
      } else if (e.code === 'ArrowDown') { 
        setBoxPos(p => ({ ...p, z: p.z - step }));
      }
    };
    
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, []);




  // 3D 边界框 RANSAC 地平面“磁吸自动贴合”算子
  useEffect(() => {
    if (!groundSnapEnabled || !groundPlane) return;
    const [A, B, C, D] = groundPlane;
    if (Math.abs(C) < 0.1) return; // 容错，防止垂直面除以 0

    // 计算 BBox 底部贴合地面时的中心 Z 坐标：z_box = z_ground + depth / 2
    // A*x + B*y + C*z + D = 0 => z_ground = -(A*x + B*y + D) / C
    const zGround = -(A * boxPos.x + B * boxPos.y + D) / C;
    const targetZ = zGround + boxSize.d / 2;

    // 只有当误差大于一定阈值时才进行修正，防止微小浮点数抖动造成更新死循环
    if (Math.abs(boxPos.z - targetZ) > 1e-4) {
      setBoxPos(prev => ({ ...prev, z: targetZ }));
    }
  }, [boxPos.x, boxPos.y, boxSize.d, groundPlane, groundSnapEnabled, setBoxPos]);

  return (
    <div ref={containerRef} className="flex-column gap-15" style={{ width: '100%' }}>
      <div className="flex-row justify-between align-center" style={{ padding: '0 5px' }}>
        <div className="flex-column">
          <span className="processor-canvas-title" style={{ fontSize: '15px', color: '#f3f4f6' }}>
            🛰️ WebGL GPU 硬件加速点云视口 (Shader Accelerated Context)
          </span>
          <span style={{ fontSize: '11px', color: 'rgba(255, 255, 255, 0.4)', marginTop: '2px' }}>
            鼠标左键拖拽旋转视角 | 滚轮缩放 | 键盘 <b>W/S/A/D</b> 平移 BBox，<b>Q/E</b> 旋转偏航角，<b>↑/↓</b> 调整高度
          </span>
        </div>
        <div className="flex-row gap-10 align-center">
          <label className="switch-container" style={{ display: 'flex', alignItems: 'center', gap: '5px', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={groundSnapEnabled}
              onChange={(e) => {
                setGroundSnapEnabled(e.target.checked);
                showToast(e.target.checked ? "🧲 地平面自动磁吸贴合已开启" : "🔓 地平面自动磁吸贴合已关闭", "success");
              }}
              style={{ cursor: 'pointer' }}
            />
            <span style={{ fontSize: '11px', color: groundSnapEnabled ? '#d946ef' : 'rgba(255, 255, 255, 0.6)', fontWeight: 'bold' }}>
              🧲 Ground Snap
            </span>
          </label>
          <button
            onClick={() => {
              setRotX(0.5);
              setRotY(0.8);
              setZoom(300);
              setBoxPos({ x: 0.2, y: 2.0, z: -0.5 });
              setBoxYaw(0.3);
              showToast("已重置 3D 点云视角与边界框参数", "success");
            }}
            className="btn-secondary"
            style={{ padding: '4px 10px', fontSize: '11px', height: '24px' }}
          >
            🔄 重置视角
          </button>
        </div>
      </div>

      <div className="flex-row gap-15" style={{ width: '100%', minHeight: '380px' }}>
        {/* WebGL 混合加速画布容器 */}
        <div 
          style={{
            flex: 1,
            position: 'relative',
            border: '1px solid rgba(255,255,255,0.08)',
            borderRadius: '12px',
            overflow: 'hidden',
            cursor: isDragging ? 'grabbing' : 'grab',
            backgroundColor: currentTheme === 'light' ? '#f8fafc' : '#0b0f17'
          }}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerLeave={handlePointerUp}
          onWheel={handleWheel}
        >
          {/* 下层：WebGL 显卡直接渲染百万级粒子 */}
          <canvas 
            ref={glCanvasRef} 
            width={640} 
            height={380} 
            style={{ width: '100%', height: '100%', display: 'block', position: 'absolute', top: 0, left: 0 }}
          />

          {/* FPS自适应流畅模式霓虹徽章 */}
          {isSmoothMode && (
            <div style={{
              position: 'absolute',
              top: '15px',
              right: '15px',
              zIndex: 9,
              backgroundColor: 'rgba(234, 179, 8, 0.95)',
              color: '#000000',
              fontFamily: 'Orbitron, monospace',
              fontWeight: 'bold',
              fontSize: '10px',
              padding: '4px 8px',
              borderRadius: '4px',
              boxShadow: '0 0 10px rgba(234, 179, 8, 0.6)',
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
              pointerEvents: 'none',
              animation: 'pulse 1.5s infinite alternate'
            }}>
              <span>⚠️ 流畅模式 (Density Auto-Scaled)</span>
            </div>
          )}

          {/* 三视图联动 HUD Panel (折叠抽屉式，极佳地释放 3D 视野) */}
          <div style={{
            position: 'absolute',
            top: '15px',
            left: '15px',
            zIndex: 8,
            pointerEvents: 'auto', // 启用交互以允许点击切换
            display: 'flex',
            flexDirection: 'column',
            gap: '8px',
            backgroundColor: 'rgba(5, 8, 15, 0.85)',
            backdropFilter: 'blur(10px)',
            border: '1px solid rgba(0, 246, 255, 0.25)',
            borderRadius: '10px',
            padding: '10px',
            boxShadow: '0 8px 24px rgba(0,0,0,0.6), 0 0 15px rgba(0,246,255,0.08)'
          }}>
            <div style={{ 
              display: 'flex', 
              justifyContent: 'space-between', 
              alignItems: 'center',
              borderBottom: '1px solid rgba(0,246,255,0.2)', 
              paddingBottom: '5px', 
              marginBottom: '2px', 
              width: '376px',
              fontFamily: 'Orbitron, monospace',
              cursor: 'pointer',
              userSelect: 'none'
            }}
            onClick={() => setShowMonitorPanel(p => !p)}
            title={showMonitorPanel ? "点击折叠三视图视口，释放 WebGL 三维空间" : "点击展开三视图视口，进行精密标定对齐"}
            >
              <span style={{ fontSize: '9px', color: '#00f6ff', letterSpacing: '0.5px', fontWeight: 'bold' }}>
                🛰️ TRIPLE-VIEW ALIGNMENT MONITOR
              </span>
              <button 
                type="button"
                style={{
                  background: 'rgba(0, 246, 255, 0.08)',
                  border: '1px solid rgba(0, 246, 255, 0.3)',
                  color: '#00f6ff',
                  borderRadius: '4px',
                  fontSize: '9px',
                  cursor: 'pointer',
                  padding: '1px 5px',
                  fontWeight: 'bold',
                  display: 'flex',
                  alignItems: 'center',
                  fontFamily: 'monospace'
                }}
              >
                {showMonitorPanel ? '[-] COLLAPSE' : '[+] EXPAND'}
              </button>
            </div>
            
            <div style={{ 
              display: 'flex', 
              gap: '8px',
              maxHeight: showMonitorPanel ? '150px' : '0px',
              opacity: showMonitorPanel ? 1 : 0,
              overflow: 'hidden',
              transition: 'all 0.35s cubic-bezier(0.4, 0, 0.2, 1)'
            }}>
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                <canvas 
                  ref={bevCanvasRef} 
                  width={120} 
                  height={120} 
                  style={{ 
                    border: '1px solid rgba(255,255,255,0.08)', 
                    borderRadius: '4px', 
                    backgroundColor: currentTheme === 'light' ? '#f1f5f9' : '#04060a',
                    cursor: 'move'
                  }}
                  onPointerDown={(e) => handlePointerDownGeneric(e, 'bev')}
                  onPointerMove={(e) => handlePointerMoveGeneric(e, 'bev')}
                  onPointerUp={handlePointerUp}
                  onPointerLeave={handlePointerUp}
                />
                <span style={{ fontSize: '8px', color: 'rgba(255,255,255,0.4)', marginTop: '2px', fontFamily: 'monospace' }}>BEV (X-Y)</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                <canvas 
                  ref={frontCanvasRef} 
                  width={120} 
                  height={120} 
                  style={{ 
                    border: '1px solid rgba(255,255,255,0.08)', 
                    borderRadius: '4px', 
                    backgroundColor: currentTheme === 'light' ? '#f1f5f9' : '#04060a',
                    cursor: 'move'
                  }}
                  onPointerDown={(e) => handlePointerDownGeneric(e, 'front')}
                  onPointerMove={(e) => handlePointerMoveGeneric(e, 'front')}
                  onPointerUp={handlePointerUp}
                  onPointerLeave={handlePointerUp}
                />
                <span style={{ fontSize: '8px', color: 'rgba(255,255,255,0.4)', marginTop: '2px', fontFamily: 'monospace' }}>FRONT (X-Z)</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                <canvas 
                  ref={sideCanvasRef} 
                  width={120} 
                  height={120} 
                  style={{ 
                    border: '1px solid rgba(255,255,255,0.08)', 
                    borderRadius: '4px', 
                    backgroundColor: currentTheme === 'light' ? '#f1f5f9' : '#04060a',
                    cursor: 'move'
                  }}
                  onPointerDown={(e) => handlePointerDownGeneric(e, 'side')}
                  onPointerMove={(e) => handlePointerMoveGeneric(e, 'side')}
                  onPointerUp={handlePointerUp}
                  onPointerLeave={handlePointerUp}
                />
                <span style={{ fontSize: '8px', color: 'rgba(255,255,255,0.4)', marginTop: '2px', fontFamily: 'monospace' }}>SIDE (Y-Z)</span>
              </div>
            </div>
          </div>

          {/* Loading 动画遮罩层 */}
          {isProcessing && (
            <div style={{
              position: 'absolute',
              top: 0,
              left: 0,
              right: 0,
              bottom: 0,
              backgroundColor: 'rgba(11, 15, 23, 0.75)',
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '12px',
              color: '#38bdf8',
              fontSize: '11px',
              fontFamily: 'monospace',
              zIndex: 10,
              backdropFilter: 'blur(3px)',
              pointerEvents: 'none'
            }}>
              <div style={{
                width: '24px',
                height: '24px',
                border: '2px solid rgba(56, 189, 248, 0.2)',
                borderTopColor: '#38bdf8',
                borderRadius: '50%',
                animation: 'spin 0.8s linear infinite'
              }}></div>
              <span>🛸 NumPy Voxel Downsampling...</span>
              <style>{`
                @keyframes spin {
                  to { transform: rotate(360deg); }
                }
                @keyframes pulse {
                  from { opacity: 0.85; box-shadow: 0 0 8px rgba(234, 179, 8, 0.4); }
                  to { opacity: 1.0; box-shadow: 0 0 16px rgba(234, 179, 8, 0.8); }
                }
              `}</style>
            </div>
          )}
          {/* 雷达指南针 */}
          <div style={{
            position: 'absolute',
            bottom: '15px',
            right: '15px',
            pointerEvents: 'none',
            color: 'rgba(255,255,255,0.4)',
            fontSize: '10px',
            fontFamily: 'monospace',
            backgroundColor: 'rgba(0,0,0,0.4)',
            padding: '6px 10px',
            borderRadius: '6px',
            border: '1px solid rgba(255,255,255,0.05)',
            zIndex: 5
          }}>
            X-Rot: {rotX.toFixed(2)} rad<br />
            Y-Rot: {rotY.toFixed(2)} rad<br />
            Yaw: {(boxYaw * (180 / Math.PI)).toFixed(1)}°
          </div>
        </div>

        {/* 3D 标定框参数微调控制面板 */}
        <div style={{
          width: '240px',
          backgroundColor: 'rgba(15, 23, 42, 0.5)',
          border: '1px solid rgba(255,255,255,0.08)',
          borderRadius: '12px',
          padding: '15px',
          display: 'flex',
          flexDirection: 'column',
          gap: '15px',
          zIndex: 6
        }}>
          <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#f3f4f6', borderBottom: '1px solid rgba(255,255,255,0.1)', paddingBottom: '8px' }}>
            立体边界框三维微调
          </span>
          <div style={{ fontSize: '9px', color: 'var(--text-muted)', background: 'rgba(255,255,255,0.01)', padding: '6px 8px', borderRadius: '6px', border: '1px solid var(--border-color)', lineHeight: '1.3' }}>
            💡 <b>系统架构演进</b>：目前依靠 Canvas 2D/3D 混合投影。未来将平滑迁移至 Three.js / React Three Fiber 3D 渲染器，以支持完整的三维空间 Raycasting 鼠标碰撞拉伸。
          </div>
          
          {/* 中心位置 XYZ */}
          <div className="flex-column gap-5">
            <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>中心位置 X / Y / Z (m)</span>
            <div className="flex-row gap-5">
              <input
                type="number"
                step="0.05"
                value={boxPos.x.toFixed(2)}
                onChange={(e) => setBoxPos(p => ({ ...p, x: parseFloat(e.target.value) || 0 }))}
                className="input-field"
                style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
              />
              <input
                type="number"
                step="0.05"
                value={boxPos.y.toFixed(2)}
                onChange={(e) => setBoxPos(p => ({ ...p, y: parseFloat(e.target.value) || 0 }))}
                className="input-field"
                style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
              />
              <input
                type="number"
                step="0.05"
                value={boxPos.z.toFixed(2)}
                onChange={(e) => setBoxPos(p => ({ ...p, z: parseFloat(e.target.value) || 0 }))}
                className="input-field"
                style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
              />
            </div>
          </div>

          {/* 尺寸大小 W / L / H */}
          <div className="flex-column gap-5">
            <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>尺寸大小 宽 / 长 / 高 (m)</span>
            <div className="flex-row gap-5">
              <input
                type="number"
                step="0.1"
                min="0.1"
                value={boxSize.w.toFixed(1)}
                onChange={(e) => setBoxSize(s => ({ ...s, w: Math.max(0.1, parseFloat(e.target.value) || 1) }))}
                className="input-field"
                style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
              />
              <input
                type="number"
                step="0.1"
                min="0.1"
                value={boxSize.h.toFixed(1)}
                onChange={(e) => setBoxSize(s => ({ ...s, h: Math.max(0.1, parseFloat(e.target.value) || 1) }))}
                className="input-field"
                style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
              />
              <input
                type="number"
                step="0.1"
                min="0.1"
                value={boxSize.d.toFixed(1)}
                onChange={(e) => setBoxSize(s => ({ ...s, d: Math.max(0.1, parseFloat(e.target.value) || 1) }))}
                className="input-field"
                style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
              />
            </div>
          </div>

          {/* 偏航角 Yaw */}
          <div className="flex-column gap-5">
            <div className="flex-row justify-between">
              <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>车辆主偏航角 Yaw</span>
              <span style={{ fontSize: '11px', color: '#a855f7', fontFamily: 'monospace' }}>{(boxYaw * (180 / Math.PI)).toFixed(0)}°</span>
            </div>
            <input
              type="range"
              min="-3.14"
              max="3.14"
              step="0.05"
              value={boxYaw}
              onChange={(e) => setBoxYaw(parseFloat(e.target.value))}
              className="range-slider"
            />
          </div>

          {/* CTRV 状态预测与时序外推轨迹控制器 */}
          <div style={{ 
            borderTop: '1px dashed rgba(255,255,255,0.08)', 
            paddingTop: '12px',
            display: 'flex',
            flexDirection: 'column',
            gap: '12px'
          }}>
            <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#d946ef', display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#d946ef', display: 'inline-block', boxShadow: '0 0 6px #d946ef' }} />
              CTRV 卡尔曼状态轨迹控制器
            </span>

            {/* 模型选择 */}
            <div className="flex-row gap-5 justify-between align-center" style={{ fontSize: '10px' }}>
              <span style={{ color: 'rgba(255,255,255,0.5)' }}>卡尔曼运动模型:</span>
              <div className="tab-select-container" style={{ margin: 0, height: '20px' }}>
                <button
                  type="button"
                  onClick={() => setKalmanModelType('ca')}
                  className={`tab-select-btn ${kalmanModelType === 'ca' ? 'active' : ''}`}
                  style={{ padding: '0 8px', fontSize: '9px', height: '18px' }}
                >
                  恒加速 (CA)
                </button>
                <button
                  type="button"
                  onClick={() => setKalmanModelType('ctrv')}
                  className={`tab-select-btn ${kalmanModelType === 'ctrv' ? 'active' : ''}`}
                  style={{ padding: '0 8px', fontSize: '9px', height: '18px' }}
                >
                  恒速度 (CTRV)
                </button>
              </div>
            </div>

            {/* 预测步数 N */}
            <div className="flex-column gap-4">
              <div className="flex-row justify-between" style={{ fontSize: '9px' }}>
                <span style={{ color: 'rgba(255,255,255,0.5)' }}>未来预测步数 (Steps N):</span>
                <span style={{ color: '#d946ef', fontFamily: 'monospace', fontWeight: 'bold' }}>{predictSteps} 帧</span>
              </div>
              <input
                type="range"
                min="2"
                max="15"
                step="1"
                value={predictSteps}
                onChange={(e) => setPredictSteps(parseInt(e.target.value))}
                className="range-slider"
                style={{ height: '3px' }}
              />
            </div>

            {/* 过程噪声 Q */}
            <div className="flex-column gap-4">
              <div className="flex-row justify-between" style={{ fontSize: '9px' }}>
                <span style={{ color: 'rgba(255,255,255,0.5)' }}>过程噪声 (Cov Q):</span>
                <span style={{ color: '#00f6ff', fontFamily: 'monospace', fontWeight: 'bold' }}>{processNoiseQ.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min="0.01"
                max="0.50"
                step="0.01"
                value={processNoiseQ}
                onChange={(e) => setProcessNoiseQ(parseFloat(e.target.value))}
                className="range-slider"
                style={{ height: '3px' }}
              />
            </div>

            {/* 测量噪声 R */}
            <div className="flex-column gap-4">
              <div className="flex-row justify-between" style={{ fontSize: '9px' }}>
                <span style={{ color: 'rgba(255,255,255,0.5)' }}>测量噪声 (Cov R):</span>
                <span style={{ color: '#ffd700', fontFamily: 'monospace', fontWeight: 'bold' }}>{measurementNoiseR.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min="0.01"
                max="1.00"
                step="0.01"
                value={measurementNoiseR}
                onChange={(e) => setMeasurementNoiseR(parseFloat(e.target.value))}
                className="range-slider"
                style={{ height: '3px' }}
              />
            </div>

            {/* 纵向速度和加速度 */}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
              <div className="flex-column gap-4">
                <span style={{ fontSize: '9px', color: 'rgba(255,255,255,0.5)' }}>纵向速 v_lon (m/s)</span>
                <input
                  type="number"
                  step="0.1"
                  value={velocityLong}
                  onChange={(e) => setVelocityLong(parseFloat(e.target.value) || 0)}
                  className="input-field"
                  style={{ padding: '3px', fontSize: '9px', textAlign: 'center' }}
                />
              </div>
              {kalmanModelType === 'ca' ? (
                <div className="flex-column gap-4">
                  <span style={{ fontSize: '9px', color: 'rgba(255,255,255,0.5)' }}>纵加 a_lon (m/s²)</span>
                  <input
                    type="number"
                    step="0.1"
                    value={accelerationLong}
                    onChange={(e) => setAccelerationLong(parseFloat(e.target.value) || 0)}
                    className="input-field"
                    style={{ padding: '3px', fontSize: '9px', textAlign: 'center' }}
                  />
                </div>
              ) : (
                <div className="flex-column gap-4">
                  <span style={{ fontSize: '9px', color: 'rgba(255,255,255,0.5)' }}>侧向速 v_lat (m/s)</span>
                  <input
                    type="number"
                    step="0.1"
                    value={velocityLat}
                    onChange={(e) => setVelocityLat(parseFloat(e.target.value) || 0)}
                    className="input-field"
                    style={{ padding: '3px', fontSize: '9px', textAlign: 'center' }}
                  />
                </div>
              )}
            </div>
          </div>

          {/* 控制选项 */}
          <div className="flex-column gap-10" style={{ marginTop: '5px' }}>
            <button
              onClick={handleSave3DBox}
              className="btn-primary"
              style={{ padding: '8px 12px', fontSize: '12px', width: '100%', gap: '6px' }}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                <path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2zM17 21v-8H7v8M7 3v5h8"/>
              </svg>
              保存 3D 标注框
            </button>

            <button
              onClick={runOrtWebFitting}
              disabled={ortLoading || !ortLoaded}
              className="btn-secondary"
              style={{
                padding: '8px 12px',
                fontSize: '12px',
                width: '100%',
                borderColor: 'rgba(217, 70, 239, 0.4)',
                color: '#d946ef',
                background: 'rgba(217, 70, 239, 0.05)',
                cursor: (ortLoading || !ortLoaded) ? 'not-allowed' : 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: '6px'
              }}
            >
              {ortLoading ? "⏳ ORT-Web 加载中..." : "⚡ ORT-Web 端侧极速拟合"}
            </button>

            <button
              onClick={runDownstreamInference}
              disabled={modelLoading}
              className="btn-secondary"
              style={{ padding: '8px 12px', fontSize: '12px', width: '100%', borderColor: 'rgba(239, 68, 68, 0.4)', color: '#ef4444', background: 'rgba(239, 68, 68, 0.05)', cursor: modelLoading ? 'not-allowed' : 'pointer' }}
            >
              {modelLoading ? "⚡ AI 推理计算中..." : "⚡ 下游模型推理比对"}
            </button>
            
            <button
              onClick={() => setShowCalibPanel(p => !p)}
              className="btn-secondary"
              style={{ padding: '8px 12px', fontSize: '12px', width: '100%' }}
            >
              {showCalibPanel ? "收起标定参数" : "🎯 相机标定调节"}
            </button>
          </div>

          {/* 🚀 DOWNSTREAM MODEL 3D EVALUATION 比对面板 */}
          {showDownstreamPanel && predBox && (
            <div style={{
              width: '100%',
              backgroundColor: 'rgba(239, 68, 68, 0.05)',
              border: '1.5px solid rgba(239, 68, 68, 0.3)',
              borderRadius: '12px',
              padding: '12px 15px',
              marginTop: '15px'
            }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '11px', color: '#ef4444', fontWeight: 'bold', borderBottom: '1px solid rgba(255,255,255,0.06)', paddingBottom: '5px', marginBottom: '8px', fontFamily: 'Orbitron, monospace' }}>
                <span>🚀 DOWNSTREAM MODEL 3D EVALUATION | 下游感知模型对比大盘</span>
                <span style={{ fontSize: '9px', background: 'rgba(239, 68, 68, 0.2)', padding: '1px 5px', borderRadius: '3px' }}>PointPillars / ONNX</span>
              </div>
              
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '10px', fontSize: '10px', color: 'rgba(255,255,255,0.7)', fontFamily: 'monospace' }}>
                <div>
                  <span style={{ color: 'rgba(255,255,255,0.4)' }}>真值 (Ground Truth): </span>
                  <span style={{ color: '#00f6ff' }}>[{boxPos.x.toFixed(2)}, {boxPos.y.toFixed(2)}, {boxPos.z.toFixed(2)}]</span>
                </div>
                <div>
                  <span style={{ color: 'rgba(255,255,255,0.4)' }}>推理预测 (Predict): </span>
                  <span style={{ color: '#ef4444' }}>[{predBox.box_pos.x.toFixed(2)}, {predBox.box_pos.y.toFixed(2)}, {predBox.box_pos.z.toFixed(2)}]</span>
                </div>
                <div>
                  <span style={{ color: 'rgba(255,255,255,0.4)' }}>预测尺寸 (w/h/d): </span>
                  <span>{predBox.box_size.w.toFixed(2)}x{predBox.box_size.h.toFixed(2)}x{predBox.box_size.d.toFixed(2)}</span>
                </div>
                <div>
                  <span style={{ color: 'rgba(255,255,255,0.4)' }}>偏航预测 (Yaw): </span>
                  <span>{(predBox.box_yaw * 180 / Math.PI).toFixed(0)}°</span>
                </div>
              </div>

              {/* 3D IoU 发光大盘 */}
              <div style={{ marginTop: '10px', background: 'rgba(0, 0, 0, 0.4)', padding: '8px 10px', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.04)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div>
                  <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.4)' }}>三维重合度 3D IoU</div>
                  <div style={{ fontSize: '18px', fontWeight: 'bold', color: iou3D >= 0.5 ? 'var(--accent-color)' : '#f59e0b', fontFamily: 'Orbitron, monospace', textShadow: iou3D >= 0.5 ? '0 0 10px rgba(16, 185, 129, 0.4)' : '0 0 10px rgba(245, 158, 11, 0.4)' }}>
                    {(iou3D * 100).toFixed(1)}%
                  </div>
                </div>
                <div style={{ fontSize: '10px', color: iou3D >= 0.5 ? 'var(--accent-color)' : '#f59e0b', textAlign: 'right' }}>
                  {iou3D >= 0.7 ? "💎 契合度极佳 (Excellent)" : iou3D >= 0.5 ? "✓ 正常重叠 (Acceptable)" : "⚠️ 重叠率偏低 (Low Overlap)"}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 5.1. 标定参数精细化调节子面板 */}
      <div 
        ref={calibPanelRef} 
        style={{ 
          width: '100%', 
          backgroundColor: 'rgba(15, 23, 42, 0.4)', 
          border: '1px solid rgba(255,255,255,0.06)', 
          borderRadius: '12px', 
          padding: showCalibPanel ? '15px' : '0', 
          display: showCalibPanel ? 'flex' : 'none',
          flexDirection: 'column', 
          gap: '15px' 
        }}
      >
        <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#38bdf8', display: 'flex', alignItems: 'center', gap: '6px' }}>
          📐 相机与 3D 激光雷达传感器跨模态联合校准 (Camera-to-Lidar Calibration Matrix)
        </span>
        
        <div className="flex-row gap-15" style={{ flexWrap: 'wrap', width: '100%' }}>
          {/* 平移 T_x, T_y, T_z */}
          <div className="flex-column gap-5" style={{ flex: '1 1 23%', minWidth: '220px' }}>
            <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)', display: 'flex', justifyContent: 'space-between' }}>
              <span>外参平移向量 T (X/Y/Z) m</span>
              <span style={{ color: '#00f6ff', fontFamily: 'monospace', fontWeight: 'bold' }}>[{calibration.T.x.toFixed(2)}, {calibration.T.y.toFixed(2)}, {calibration.T.z.toFixed(2)}]</span>
            </span>
            <div className="flex-column gap-8" style={{ background: 'rgba(255,255,255,0.01)', padding: '8px 10px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.03)' }}>
              <div className="flex-row gap-10 align-center">
                <span style={{ fontSize: '9px', width: '20px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>T.x</span>
                <input
                  type="range"
                  min="-3.0"
                  max="3.0"
                  step="0.01"
                  value={calibration.T.x}
                  onChange={(e) => setCalibration(c => ({ ...c, T: { ...c.T, x: parseFloat(e.target.value) || 0 } }))}
                  style={{ flex: 1, height: '4px', cursor: 'pointer' }}
                />
              </div>
              <div className="flex-row gap-10 align-center">
                <span style={{ fontSize: '9px', width: '20px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>T.y</span>
                <input
                  type="range"
                  min="-3.0"
                  max="5.0"
                  step="0.01"
                  value={calibration.T.y}
                  onChange={(e) => setCalibration(c => ({ ...c, T: { ...c.T, y: parseFloat(e.target.value) || 0 } }))}
                  style={{ flex: 1, height: '4px', cursor: 'pointer' }}
                />
              </div>
              <div className="flex-row gap-10 align-center">
                <span style={{ fontSize: '9px', width: '20px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>T.z</span>
                <input
                  type="range"
                  min="-3.0"
                  max="3.0"
                  step="0.01"
                  value={calibration.T.z}
                  onChange={(e) => setCalibration(c => ({ ...c, T: { ...c.T, z: parseFloat(e.target.value) || 0 } }))}
                  style={{ flex: 1, height: '4px', cursor: 'pointer' }}
                />
              </div>
            </div>
          </div>

          {/* 相机内参 fx, fy */}
          <div className="flex-column gap-5" style={{ flex: '1 1 23%', minWidth: '200px' }}>
            <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)', display: 'flex', justifyContent: 'space-between' }}>
              <span>相机焦距 K.fx / K.fy (px)</span>
              <span style={{ color: '#00f6ff', fontFamily: 'monospace', fontWeight: 'bold' }}>{calibration.K.fx.toFixed(0)}/{calibration.K.fy.toFixed(0)}</span>
            </span>
            <div className="flex-column gap-8" style={{ background: 'rgba(255,255,255,0.01)', padding: '8px 10px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.03)' }}>
              <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
                <span style={{ fontSize: '9px', width: '25px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>K.fx</span>
                <input
                  type="range"
                  min="100"
                  max="1500"
                  step="1"
                  value={calibration.K.fx}
                  onChange={(e) => setCalibration(c => ({ ...c, K: { ...c.K, fx: parseFloat(e.target.value) || 100 } }))}
                  style={{ flex: 1, height: '4px', cursor: 'pointer' }}
                />
              </div>
              <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
                <span style={{ fontSize: '9px', width: '25px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>K.fy</span>
                <input
                  type="range"
                  min="100"
                  max="1500"
                  step="1"
                  value={calibration.K.fy}
                  onChange={(e) => setCalibration(c => ({ ...c, K: { ...c.K, fy: parseFloat(e.target.value) || 100 } }))}
                  style={{ flex: 1, height: '4px', cursor: 'pointer' }}
                />
              </div>
            </div>
          </div>

          {/* 相机光心 cx, cy */}
          <div className="flex-column gap-5" style={{ flex: '1 1 23%', minWidth: '200px' }}>
            <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)', display: 'flex', justifyContent: 'space-between' }}>
              <span>光心原点 K.cx / K.cy (px)</span>
              <span style={{ color: '#00f6ff', fontFamily: 'monospace', fontWeight: 'bold' }}>{calibration.K.cx.toFixed(0)}/{calibration.K.cy.toFixed(0)}</span>
            </span>
            <div className="flex-column gap-8" style={{ background: 'rgba(255,255,255,0.01)', padding: '8px 10px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.03)' }}>
              <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
                <span style={{ fontSize: '9px', width: '25px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>K.cx</span>
                <input
                  type="range"
                  min="50"
                  max="960"
                  step="1"
                  value={calibration.K.cx}
                  onChange={(e) => setCalibration(c => ({ ...c, K: { ...c.K, cx: parseFloat(e.target.value) || 0 } }))}
                  style={{ flex: 1, height: '4px', cursor: 'pointer' }}
                />
              </div>
              <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
                <span style={{ fontSize: '9px', width: '25px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>K.cy</span>
                <input
                  type="range"
                  min="50"
                  max="640"
                  step="1"
                  value={calibration.K.cy}
                  onChange={(e) => setCalibration(c => ({ ...c, K: { ...c.K, cy: parseFloat(e.target.value) || 0 } }))}
                  style={{ flex: 1, height: '4px', cursor: 'pointer' }}
                />
              </div>
            </div>
          </div>

          {/* 俯仰角 pitch 与 地平面 groundZ */}
          <div className="flex-column gap-5" style={{ flex: '1 1 23%', minWidth: '180px' }}>
            <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)', display: 'flex', justifyContent: 'space-between' }}>
              <span>俯仰 pitch (°) / 地面 (m)</span>
              <span style={{ color: '#00f6ff', fontFamily: 'monospace', fontWeight: 'bold' }}>{calibration.pitch.toFixed(1)}°/{calibration.groundZ.toFixed(2)}m</span>
            </span>
            <div className="flex-column gap-8" style={{ background: 'rgba(255,255,255,0.01)', padding: '8px 10px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.03)' }}>
              <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
                <span style={{ fontSize: '9px', width: '32px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>pitch</span>
                <input
                  type="range"
                  min="-45.0"
                  max="45.0"
                  step="0.1"
                  value={calibration.pitch}
                  onChange={(e) => setCalibration(c => ({ ...c, pitch: parseFloat(e.target.value) || 0 }))}
                  style={{ flex: 1, height: '4px', cursor: 'pointer' }}
                />
              </div>
              <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
                <span style={{ fontSize: '9px', width: '32px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>grndZ</span>
                <input
                  type="range"
                  min="-3.0"
                  max="1.0"
                  step="0.05"
                  value={calibration.groundZ}
                  onChange={(e) => setCalibration(c => ({ ...c, groundZ: parseFloat(e.target.value) || -1.5 }))}
                  style={{ flex: 1, height: '4px', cursor: 'pointer' }}
                />
              </div>
            </div>
          </div>
        </div>

        <div className="flex-row justify-end" style={{ width: '100%' }}>
          <button
            onClick={handleSaveCalibrationSettings}
            disabled={isSavingCalibration}
            className="btn-primary"
            style={{ padding: '6px 15px', fontSize: '11px', height: '28px', minWidth: '110px' }}
          >
            {isSavingCalibration ? "保存中..." : "🎯 写入配置文件"}
          </button>
        </div>
      </div>

      {/* 3D 点云高性能控制面板（RANSAC与点云特征展示） */}
      <div className="glass-panel flex-row gap-20" style={{ width: '100%', padding: '15px', flexWrap: 'wrap' }}>
        {/* RANSAC 自动地面过滤 */}
        <div className="flex-column gap-8" style={{ flex: '1 1 200px' }}>
          <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#f3f4f6' }}>RANSAC 地面拟合算子</span>
          <div className="flex-row gap-10 align-center">
            <label className="switch-container" style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={hideGround}
                onChange={(e) => setHideGround(e.target.checked)}
                style={{ cursor: 'pointer' }}
              />
              <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.6)' }}>自动隐藏提取的参考地面</span>
            </label>
          </div>
          <span style={{ fontSize: '10px', color: 'rgba(255, 255, 255, 0.3)' }}>
            通过 RANSAC 算法进行平面几何分割，获取地面点云哈希并进行排除。
          </span>
        </div>

        {/* 渲染着色模式 */}
        <div className="flex-column gap-8" style={{ flex: '1 1 240px' }}>
          <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#f3f4f6' }}>冷光渲染着色模式</span>
          <div className="flex-row gap-5">
            <button
              onClick={() => setColorMode('depth')}
              className={colorMode === 'depth' ? 'btn-primary' : 'btn-secondary'}
              style={{ padding: '4px 8px', fontSize: '10px', height: '24px' }}
            >
              🌌 距离 (Depth)
            </button>
            <button
              onClick={() => setColorMode('height')}
              className={colorMode === 'height' ? 'btn-primary' : 'btn-secondary'}
              style={{ padding: '4px 8px', fontSize: '10px', height: '24px' }}
            >
              🌈 高度 (Height)
            </button>
            <button
              onClick={() => setColorMode('intensity')}
              className={colorMode === 'intensity' ? 'btn-primary' : 'btn-secondary'}
              style={{ padding: '4px 8px', fontSize: '10px', height: '24px' }}
            >
              ⚡ 强度 (Intensity)
            </button>
          </div>
          <span style={{ fontSize: '10px', color: 'rgba(255, 255, 255, 0.3)' }}>
            Depth 渲染蓝紫；Height 渲染高度；Intensity 依据反射率渐变。
          </span>
        </div>

        {/* 点云自适应反射率低通滤波 */}
        <div className="flex-column gap-8" style={{ flex: '1 1 200px' }}>
          <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#f3f4f6' }}>反射强度噪点低通滤波</span>
          <div className="flex-column gap-5">
            <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'flex', justifyContent: 'between' }}>
              最低过滤强度 (Min Intensity): <b style={{ color: '#d946ef' }}>{minIntensity.toFixed(2)}</b>
            </span>
            <input
              type="range"
              min="0.00"
              max="0.80"
              step="0.05"
              value={minIntensity}
              onChange={(e) => setMinIntensity(parseFloat(e.target.value))}
              className="range-slider"
            />
          </div>
          <div className="flex-column gap-5" style={{ marginTop: '6px' }}>
            <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'flex', justifyContent: 'between' }}>
              粒子强度对大小贡献度: <b style={{ color: '#d946ef' }}>{intensitySizeScale.toFixed(2)}</b>
            </span>
            <input
              type="range"
              min="0.00"
              max="2.00"
              step="0.10"
              value={intensitySizeScale}
              onChange={(e) => setIntensitySizeScale(parseFloat(e.target.value))}
              className="range-slider"
            />
          </div>
          <div className="flex-column gap-5" style={{ marginTop: '6px' }}>
            <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'flex', justifyContent: 'between' }}>
              强度色彩混合因子: <b style={{ color: '#d946ef' }}>{intensityBlend.toFixed(2)}</b>
            </span>
            <input
              type="range"
              min="0.00"
              max="1.00"
              step="0.05"
              value={intensityBlend}
              onChange={(e) => setIntensityBlend(parseFloat(e.target.value))}
              className="range-slider"
            />
          </div>
          <span style={{ fontSize: '10px', color: 'rgba(255, 255, 255, 0.3)', marginTop: '4px' }}>
            自适应粒子大小与色彩通道混合，滤除雨雪天气下的低反射率噪点（如粉尘或水雾），以提高几何标注精度。
          </span>
        </div>

        {/* 点云过滤算子控制 */}
        <div className="flex-column gap-8" style={{ flex: '2 1 350px' }}>
          <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#f3f4f6' }}>高并发 3D 直通滤波与体素压缩算子 (Voxel Filter)</span>
          <div className="flex-row gap-15">
            <div className="flex-column gap-5" style={{ flex: 1 }}>
              <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'flex', justifyContent: 'between' }}>
                体素网格大小 (Voxel Size): <b style={{ color: '#38bdf8' }}>{voxelSize}m</b>
              </span>
              <input
                type="range"
                min="0.02"
                max="0.20"
                step="0.01"
                value={voxelSize}
                onChange={(e) => setVoxelSize(parseFloat(e.target.value))}
                className="range-slider"
              />
            </div>
            <div className="flex-column gap-5" style={{ flex: 1 }}>
              <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'flex', justifyContent: 'between' }}>
                前向滤波 X 轴范围 (Range X): <b style={{ color: '#38bdf8' }}>[{xMin}, {xMax}]m</b>
              </span>
              <div className="flex-row gap-5 align-center">
                <input
                  type="number"
                  step="0.5"
                  value={xMin}
                  onChange={(e) => setXMin(parseFloat(e.target.value) || -4)}
                  className="input-field"
                  style={{ width: '45%', padding: '2px', fontSize: '9px', textAlign: 'center' }}
                />
                <span style={{ color: 'rgba(255,255,255,0.3)' }}>~</span>
                <input
                  type="number"
                  step="0.5"
                  value={xMax}
                  onChange={(e) => setXMax(parseFloat(e.target.value) || 4)}
                  className="input-field"
                  style={{ width: '45%', padding: '2px', fontSize: '9px', textAlign: 'center' }}
                />
              </div>
            </div>
          </div>
        </div>
      </div>
      
      {/* 多人共识版本冲突仲裁 HUD */}
      <ConsensusDiagnosticsHUD 
        imageId={imageId} 
        showToast={showToast} 
        onResolveConsensus={async () => {
          try {
            const res = await apiService.getLidarAnnotations(imageId);
            if (res && res.annotations && res.annotations.length > 0) {
              const ann = res.annotations[0];
              setBoxPos(ann.box_pos);
              setBoxSize(ann.box_size);
              setBoxYaw(ann.box_yaw);
            }
          } catch (err) {
            console.error("重新加载3D共识标注失败:", err);
          }
        }}
      />
    </div>
  );
}
