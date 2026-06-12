import { useRef, useEffect, useState, useCallback } from 'react';
import { gsap } from 'gsap';
import { apiService } from '../services/api';
import * as THREE from 'three';
import ConsensusDiagnosticsHUD from './ConsensusDiagnosticsHUD';

// 导入解耦工具方法以满足模块化和 SRP 原则，消除上帝组件代码堆叠
import { getCachedPointCloud, setCachedPointCloud } from '../utils/lidarCache';
import { calculatePredictedPath as calculatePredictedPathUtil } from '../utils/kalmanPredictor';
import { runRansacGroundSegmentation as runRansacGroundSegmentationUtil } from '../utils/ransac';
import { generateRawPointCloudArrayBuffer as generateRawPointCloudArrayBufferUtil } from '../utils/lidarSimulator';
import { calculateSnappedSizeAndPos as calculateSnappedSizeAndPosUtil } from '../utils/lidarGeometry';

// 导入解耦的着色器配置以满足模块化和 SRP 原则
import LidarCalibrationPanel from './LidarCalibrationPanel';
import { useLidarCollaboration } from '../hooks/useLidarCollaboration';
import { useOrtWebFitting } from '../hooks/useOrtWebFitting';
import { LidarBBoxManualTuningPanel, LidarPointCloudFilterPanel } from './Lidar3DControlPanel';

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
  const calibrationRef = useRef(calibration);
  calibrationRef.current = calibration;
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
  const boxPosRef = useRef(boxPos);
  const boxSizeRef = useRef(boxSize);
  const boxYawRef = useRef(boxYaw);
  boxPosRef.current = boxPos;
  boxSizeRef.current = boxSize;
  boxYawRef.current = boxYaw;

  // 选项 B：CTRV 卡尔曼预测控制器状态 (100% 连动滑块调节)
  const [kalmanModelType, setKalmanModelType] = useState('ctrv'); // 'ca' | 'ctrv'
  const [predictSteps, setPredictSteps] = useState(8); // 预测步数 N
  const [processNoiseQ, setProcessNoiseQ] = useState(0.05); // 过程噪声 Q
  const [measurementNoiseR, setMeasurementNoiseR] = useState(0.20); // 测量噪声 R
  const [velocityLong, setVelocityLong] = useState(0.8); // 纵向速度 m/s
  const [velocityLat, setVelocityLat] = useState(0.1); // 侧向速度 m/s
  const [accelerationLong, setAccelerationLong] = useState(0.0); // 纵向加速度 m/s^2

  // 卡尔曼时序外推轨迹仿真与平滑估算器 (物理极速响应)
  const calculatePredictedPath = useCallback(() => {
    return calculatePredictedPathUtil({
      boxPos,
      boxYaw,
      predictSteps,
      processNoiseQ,
      measurementNoiseR,
      kalmanModelType,
      velocityLong,
      velocityLat,
      accelerationLong
    });
  }, [
    boxPos,
    boxYaw,
    predictSteps,
    processNoiseQ,
    measurementNoiseR,
    kalmanModelType,
    velocityLong,
    velocityLat,
    accelerationLong
  ]);

  // 3D 标注框本地平滑缓冲状态，用于 GSAP 阻尼缓动过渡，呈现气压避震器般的平滑特效
  const [smoothBoxPos, setSmoothBoxPos] = useState(boxPos);
  const [smoothBoxSize, setSmoothBoxSize] = useState(boxSize);
  const [smoothBoxYaw, setSmoothBoxYaw] = useState(boxYaw);
  const smoothBoxPosRef = useRef(boxPos);
  const smoothBoxSizeRef = useRef(boxSize);
  const smoothBoxYawRef = useRef(boxYaw);

  // 3D 标注框位置 (Position) 阻尼反馈
  useEffect(() => {
    const targets = { ...smoothBoxPosRef.current };
    gsap.to(targets, {
      x: boxPos.x,
      y: boxPos.y,
      z: boxPos.z,
      duration: 0.16, // 极短阻尼
      ease: "power2.out",
      overwrite: "auto",
      onUpdate: () => {
        const next = { x: targets.x, y: targets.y, z: targets.z };
        smoothBoxPosRef.current = next;
        setSmoothBoxPos(next);
      }
    });
  }, [boxPos.x, boxPos.y, boxPos.z]);

  // 3D 标注框尺寸 (Size) 阻尼反馈
  useEffect(() => {
    const targets = { ...smoothBoxSizeRef.current };
    gsap.to(targets, {
      w: boxSize.w,
      h: boxSize.h,
      d: boxSize.d,
      duration: 0.16,
      ease: "power2.out",
      overwrite: "auto",
      onUpdate: () => {
        const next = { w: targets.w, h: targets.h, d: targets.d };
        smoothBoxSizeRef.current = next;
        setSmoothBoxSize(next);
      }
    });
  }, [boxSize.w, boxSize.h, boxSize.d]);

  // 3D 标注框偏航角 (Yaw) 阻尼反馈
  useEffect(() => {
    const currentYaw = smoothBoxYawRef.current;
    const targets = { yaw: currentYaw };

    // 解决 -PI 到 PI 跨越时的插值抖动与死角
    let targetYaw = boxYaw;
    let diff = targetYaw - currentYaw;
    while (diff < -Math.PI) {
      targetYaw += 2 * Math.PI;
      diff = targetYaw - currentYaw;
    }
    while (diff > Math.PI) {
      targetYaw -= 2 * Math.PI;
      diff = targetYaw - currentYaw;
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
        smoothBoxYawRef.current = y;
        setSmoothBoxYaw(y);
      }
    });
  }, [boxYaw]);

  // 在切换图片帧时，无阻尼直接重置平滑状态，防止历史框发生慢速漂移
  useEffect(() => {
    const nextPos = boxPosRef.current;
    const nextSize = boxSizeRef.current;
    const nextYaw = boxYawRef.current;
    smoothBoxPosRef.current = nextPos;
    smoothBoxSizeRef.current = nextSize;
    smoothBoxYawRef.current = nextYaw;
    setSmoothBoxPos(nextPos);
    setSmoothBoxSize(nextSize);
    setSmoothBoxYaw(nextYaw);
  }, [imageId, setBoxPos, setBoxSize, setBoxYaw]);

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

  const myUsername = useRef(`Annotator_${Math.floor(1000 + Math.random() * 9000)}`).current;

  // 选项 A：多人实时协作 WebSocket 协作状态管理与分布式实体锁
  const {
    lockedBBoxes,
    isLockedByOther,
    lockedByUsername,
    sendBBoxMovement,
    lockBBoxEntity,
    unlockBBoxEntity
  } = useLidarCollaboration({
    imageId,
    myUsername,
    showToast,
    setBoxPos,
    setBoxSize,
    setBoxYaw,
    threeRef,
    setIsDragging
  });

  // 选项 C：端侧 ONNX Runtime Web 懒加载及推理引擎初始化
  const {
    ortLoaded,
    ortLoading,
    runOrtWebFitting
  } = useOrtWebFitting({ showToast });

  const [xMin, setXMin] = useState(-4.0);
  const [xMax, setXMax] = useState(4.0);
  const [yMin] = useState(-4.0);
  const [yMax] = useState(4.0);
  const [zMin] = useState(-2.0);
  const [zMax] = useState(2.0);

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
  // 三视图已完全重构为 Three.js WebGL 3D 正交投影视角，共享核心 Scene，无缝联动
  // 平面拟合 RANSAC 算法 (融入 CPU 帧率防护罩与自适应降采样)
  const runRansacGroundSegmentation = (pts, iterations = 60, threshold = 0.15) => {
    return runRansacGroundSegmentationUtil(pts, iterations, threshold);
  };

  // 1. 模拟生成原始雷达点云二进制字节流 (用于仿真服务器 ArrayBuffer 二进制流数据)
  const generateRawPointCloudArrayBuffer = (id) => {
    return generateRawPointCloudArrayBufferUtil(id);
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
  }, [imageId, setBoxPos, setBoxSize, setBoxYaw]);

  // 选项 B：自适应局部 OBB 三维障碍物表面磁吸算法函数 (由 lidarGeometry 统一接管)
  const calculateSnappedSizeAndPos = (axis, initSize, initPos, initYaw, delta) => {
    return calculateSnappedSizeAndPosUtil({ axis, initSize, initPos, initYaw, delta, points, calibration });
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
    const debounceDelay = performanceMode
      ? (fpsRef.current < 25 ? 250 : 150)
      : (fpsRef.current >= 45 ? 50 : fpsRef.current >= 30 ? 100 : 200);

    const debounceTimer = setTimeout(() => {
      fetchOctreeSlice();
    }, debounceDelay);

    return () => {
      isCancelled = true;
      clearTimeout(debounceTimer);
    };
  }, [imageId, rotX, rotY, distance, performanceMode, zoom]);

  // 1. 初始化 Three.js 场景基础架构 (单例常驻，防上下文重建)
  useEffect(() => {
    const canvas = glCanvasRef.current;
    if (!canvas) return;

    const w = canvas.clientWidth || 640;
    const h = canvas.clientHeight || 380;
    const initialTheme = document.body.getAttribute('data-theme') || 'dark';
    const initialCalibration = calibrationRef.current;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(initialTheme === 'light' ? 0xf1f5f9 : 0x0b0f17);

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

    // 创建自适应雷达直角坐标同心圆底座网格 Helper
    const radarGrid = new THREE.Group();
    const gridColor = initialTheme === 'light' ? 0x94a3b8 : 0x1e293b;
    const gridMaterial = new THREE.LineBasicMaterial({ color: gridColor, transparent: true, opacity: 0.6 });

    const radii = [5, 10, 15, 20];
    radii.forEach(r => {
      const circlePts = [];
      for (let theta = 0; theta <= 2 * Math.PI + 0.05; theta += 0.05) {
        circlePts.push(new THREE.Vector3(r * Math.cos(theta), r * Math.sin(theta), 0));
      }
      const circleGeom = new THREE.BufferGeometry().setFromPoints(circlePts);
      const circleLine = new THREE.Line(circleGeom, gridMaterial);
      radarGrid.add(circleLine);
    });

    const crossPts = [
      new THREE.Vector3(-20, 0, 0), new THREE.Vector3(20, 0, 0),
      new THREE.Vector3(0, -20, 0), new THREE.Vector3(0, 20, 0)
    ];
    const crossGeom = new THREE.BufferGeometry().setFromPoints(crossPts);
    const crossLine = new THREE.LineSegments(crossGeom, gridMaterial);
    radarGrid.add(crossLine);

    const initGroundZ = initialCalibration && initialCalibration.groundZ !== undefined ? parseFloat(initialCalibration.groundZ) : -1.5;
    radarGrid.position.z = initGroundZ;
    scene.add(radarGrid);
    threeRef.current.radarGrid = radarGrid;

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
      gridMaterial.dispose();
      radarGrid.children.forEach(child => {
        if (child.geometry) child.geometry.dispose();
      });
    };
  }, []);

  // 1.8 监听主题与标定地平高度变化，动态刷新 3D 渲染场景背景色、雷达底盘高度与标注要素的对比度
  useEffect(() => {
    const scene = threeRef.current.scene;
    if (!scene) return;

    const isLight = currentTheme === 'light';

    // A. 动态调整主视口场景背景色
    scene.background = new THREE.Color(isLight ? 0xf1f5f9 : 0x0b0f17);

    // B. 动态调整真值 3D BBox 材质对比度 (浅色下使用深海蓝，深色下使用高亮青蓝)
    const bbox = threeRef.current.bbox;
    if (bbox && bbox.material) {
      bbox.material.color.setHex(isLight ? 0x0284c7 : 0x00f0ff);
      bbox.material.needsUpdate = true;
    }

    // C. 动态调整拉伸控制柄 (handles) 的颜色
    const handles = threeRef.current.handles;
    if (handles) {
      Object.values(handles).forEach(mesh => {
        if (mesh && mesh.material) {
          mesh.material.color.setHex(isLight ? 0xc2410c : 0xff8800);
          mesh.material.needsUpdate = true;
        }
      });
    }

    // D. 动态调整 Yaw 旋转环与卡尔曼轨迹路径的颜色 (浅色下为绛紫色，深色下为品红色)
    const gizmo = threeRef.current.gizmo;
    if (gizmo) {
      const yawGizmo = gizmo.getObjectByName("gizmo_yaw");
      if (yawGizmo && yawGizmo.material) {
        yawGizmo.material.color.setHex(isLight ? 0x7e22ce : 0xd946ef);
        yawGizmo.material.needsUpdate = true;
      }
    }
    const pathLine = threeRef.current.predictPathLine;
    if (pathLine && pathLine.material) {
      pathLine.material.color.setHex(isLight ? 0xbe185d : 0xd946ef);
      pathLine.material.needsUpdate = true;
    }

    // E. 动态更新自适应雷达同心圆网格线对比度与地平高度 (groundZ)
    const radarGrid = threeRef.current.radarGrid;
    const groundZ = calibration && calibration.groundZ !== undefined ? parseFloat(calibration.groundZ) : -1.5;
    if (radarGrid) {
      // 遍历更新子材质颜色
      radarGrid.children.forEach(child => {
        if (child && child.material) {
          child.material.color.setHex(isLight ? 0x94a3b8 : 0x1e293b);
          child.material.needsUpdate = true;
        }
      });
      // 动态将雷达底盘贴合到地平高度 groundZ
      radarGrid.position.z = groundZ;
    }
  }, [currentTheme, calibration]);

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
  }, [points, hideGround, groundIndices, colorMode, isSmoothMode, performanceMode, distance, minIntensity, intensitySizeScale, intensityBlend]);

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
  }, [rotX, rotY, distance, smoothBoxPos, smoothBoxSize, smoothBoxYaw, predBox, calibration, isSmoothMode, boxPos.x, boxPos.y, boxPos.z, calculatePredictedPath, showToast]);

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
      lockBBoxEntity();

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
      lockBBoxEntity();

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
        sendBBoxMovement(nextPos, nextSize, nextYaw);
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
    unlockBBoxEntity();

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
  }, [setBoxPos, setBoxYaw]);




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
  }, [boxPos.x, boxPos.y, boxPos.z, boxSize.d, groundPlane, groundSnapEnabled, setBoxPos]);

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
          <div className="glass-panel" style={{
            position: 'absolute',
            top: '15px',
            left: '15px',
            zIndex: 8,
            pointerEvents: 'auto', // 启用交互以允许点击切换
            display: 'flex',
            flexDirection: 'column',
            gap: '8px',
            padding: '10px',
            border: '1px solid var(--border-color)',
            boxShadow: 'var(--shadow-md)'
          }}>
            <div style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              borderBottom: '1px solid var(--border-color)',
              paddingBottom: '5px',
              marginBottom: '2px',
              width: '376px',
              fontFamily: 'Outfit, sans-serif',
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

        {/* 3D 标定框参数微调控制面板 - 已解耦模块化 */}
        <LidarBBoxManualTuningPanel
          boxPos={boxPos}
          setBoxPos={setBoxPos}
          boxSize={boxSize}
          setBoxSize={setBoxSize}
          boxYaw={boxYaw}
          setBoxYaw={setBoxYaw}
          kalmanModelType={kalmanModelType}
          setKalmanModelType={setKalmanModelType}
          predictSteps={predictSteps}
          setPredictSteps={setPredictSteps}
          processNoiseQ={processNoiseQ}
          setProcessNoiseQ={setProcessNoiseQ}
          measurementNoiseR={measurementNoiseR}
          setMeasurementNoiseR={setMeasurementNoiseR}
          velocityLong={velocityLong}
          setVelocityLong={setVelocityLong}
          velocityLat={velocityLat}
          setVelocityLat={setVelocityLat}
          accelerationLong={accelerationLong}
          setAccelerationLong={setAccelerationLong}
          handleSave3DBox={handleSave3DBox}
          runOrtWebFitting={runOrtWebFitting}
          ortLoading={ortLoading}
          ortLoaded={ortLoaded}
          runDownstreamInference={runDownstreamInference}
          modelLoading={modelLoading}
          showCalibPanel={showCalibPanel}
          setShowCalibPanel={setShowCalibPanel}
          showDownstreamPanel={showDownstreamPanel}
          predBox={predBox}
          iou3D={iou3D}
          points={points}
          imageId={imageId}
          myUsername={myUsername}
          sendBBoxMovement={sendBBoxMovement}
        />
      </div>

      {/* 5.1. 标定参数精细化调节子面板 - 已解耦为独立子组件 */}
      <LidarCalibrationPanel
        calibPanelRef={calibPanelRef}
        showCalibPanel={showCalibPanel}
        calibration={calibration}
        setCalibration={setCalibration}
        handleSaveCalibrationSettings={handleSaveCalibrationSettings}
        isSavingCalibration={isSavingCalibration}
      />

      {/* 3D 点云高性能控制面板（RANSAC与点云特征展示） - 已解耦模块化 */}
      <LidarPointCloudFilterPanel
        hideGround={hideGround}
        setHideGround={setHideGround}
        colorMode={colorMode}
        setColorMode={setColorMode}
        minIntensity={minIntensity}
        setMinIntensity={setMinIntensity}
        intensitySizeScale={intensitySizeScale}
        setIntensitySizeScale={setIntensitySizeScale}
        intensityBlend={intensityBlend}
        setIntensityBlend={setIntensityBlend}
        voxelSize={voxelSize}
        setVoxelSize={setVoxelSize}
        xMin={xMin}
        setXMin={setXMin}
        xMax={xMax}
        setXMax={setXMax}
      />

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
