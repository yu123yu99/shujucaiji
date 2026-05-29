import React, { useRef, useEffect, useState } from 'react';
import { gsap } from 'gsap';
import { apiService } from '../services/api';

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
  setCalibration: extSetCalibration
}) {
  const canvasRef = useRef(null);
  const containerRef = useRef(null);
  const calibPanelRef = useRef(null);

  // 标定配置状态的本地兜底与同步绑定
  const [localCalibration, setLocalCalibration] = useState({
    T: { x: 0.0, y: 0.3, z: -0.8 },
    pitch: 12.0,
    K: { fx: 520, fy: 520, cx: 320, cy: 240 },
    groundZ: -1.5
  });
  const calibration = extCalibration !== undefined ? extCalibration : localCalibration;
  const setCalibration = extSetCalibration !== undefined ? extSetCalibration : setLocalCalibration;
  const [showCalibPanel, setShowCalibPanel] = useState(false);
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
  
  // 3D Bounding Box 本地兜底状态 (中心位置, 尺寸, 偏航角)
  const [localBoxPos, setLocalBoxPos] = useState({ x: 0.0, y: 0.0, z: -0.5 });
  const [localBoxSize, setLocalBoxSize] = useState({ w: 1.2, h: 2.2, d: 1.5 });
  const [localBoxYaw, setLocalBoxYaw] = useState(0.3); // 偏航角 (Yaw)
  
  const boxPos = extBoxPos !== undefined ? extBoxPos : localBoxPos;
  const setBoxPos = extSetBoxPos !== undefined ? extSetBoxPos : setLocalBoxPos;
  const boxSize = extBoxSize !== undefined ? extBoxSize : localBoxSize;
  const setBoxSize = extSetBoxSize !== undefined ? extSetBoxSize : setLocalBoxSize;
  const boxYaw = extBoxYaw !== undefined ? extBoxYaw : localBoxYaw;
  const setBoxYaw = extSetBoxYaw !== undefined ? extSetBoxYaw : setLocalBoxYaw;

  const [points, setPoints] = useState([]);
  const [isDragging, setIsDragging] = useState(false);
  const dragStart = useRef({ x: 0, y: 0 });

  // 3D 点云高阶控制算子参数状态
  const [voxelSize, setVoxelSize] = useState(0.05); // 体素网格大小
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
  const [colorMode, setColorMode] = useState('depth'); // 'depth' (深度距离着色) 或 'height' (物理高度着色)
  const [groundIndices, setGroundIndices] = useState(new Set());

  // 平面拟合 RANSAC 算法
  const runRansacGroundSegmentation = (pts, iterations = 100, threshold = 0.15) => {
    if (pts.length < 3) return { groundIndices: new Set(), plane: [0, 0, 1, 1.5] };
    let bestPlane = [0, 0, 1, 1.5]; // 默认地面位于 Z = -1.5 附近
    let maxInliers = 0;
    let bestInliers = new Set();
    
    for (let i = 0; i < iterations; i++) {
      // 随机选取三个不重复点
      const idx1 = Math.floor(Math.random() * pts.length);
      let idx2 = Math.floor(Math.random() * pts.length);
      let idx3 = Math.floor(Math.random() * pts.length);
      while (idx2 === idx1) idx2 = Math.floor(Math.random() * pts.length);
      while (idx3 === idx1 || idx3 === idx2) idx3 = Math.floor(Math.random() * pts.length);
      
      const p1 = pts[idx1];
      const p2 = pts[idx2];
      const p3 = pts[idx3];
      
      // 平面方程 Ax + By + Cz + D = 0 的法向量系数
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
      
      // 雷达世界坐标系中，地平面的法向量必然平行或接近 Z 轴 (normalC 的绝对值很大)
      if (Math.abs(normalC) < 0.8) continue;
      
      let inliers = new Set();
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

  // 在点云生成或更新时，自动进行 RANSAC 计算并缓存在内存中
  useEffect(() => {
    if (points.length > 0) {
      const { groundIndices: indices } = runRansacGroundSegmentation(points);
      setGroundIndices(indices);
    }
  }, [points]);

  // 1. 模拟生成激光雷达 LiDAR 扇形和地平面点云数据
  useEffect(() => {
    const generatedPoints = [];
    
    // 生成地面网格点 (Z = -1.5)
    for (let x = -4; x <= 4; x += 0.4) {
      for (let y = -4; y <= 4; y += 0.4) {
        // 添加一点随机抖动以模拟物理传感器噪声
        const jitterX = (Math.random() - 0.5) * 0.05;
        const jitterY = (Math.random() - 0.5) * 0.05;
        const jitterZ = (Math.random() - 0.5) * 0.02;
        generatedPoints.push({
          x: x + jitterX,
          y: y + jitterY,
          z: -1.5 + jitterZ,
          intensity: 0.3 + Math.random() * 0.2
        });
      }
    }

    // 生成一个障碍物/汽车点云簇 (在 BoxPos 附近)
    const center = { x: 0.0, y: 0.0, z: -0.5 };
    const carW = 1.0, carH = 2.0, carD = 1.2;
    for (let i = 0; i < 450; i++) {
      // 随机在外壳上散落点
      const u = Math.random() - 0.5;
      const v = Math.random() - 0.5;
      const w = Math.random() - 0.5;
      
      // 围绕车辆中心，结合偏航角 Yaw 做局部坐标旋转
      const localX = u * carW;
      const localY = v * carH;
      const localZ = w * carD;
      
      const cosY = Math.cos(0.3);
      const sinY = Math.sin(0.3);
      
      const worldX = center.x + (localX * cosY - localY * sinY);
      const worldY = center.y + (localX * sinY + localY * cosY);
      const worldZ = center.z + localZ;
      
      generatedPoints.push({
        x: worldX + (Math.random() - 0.5) * 0.05,
        y: worldY + (Math.random() - 0.5) * 0.05,
        z: worldZ + (Math.random() - 0.5) * 0.05,
        intensity: 0.7 + Math.random() * 0.3
      });
    }

    // 生成雷达同心圆扫描线环 (LiDAR rings)
    for (let r = 1.0; r < 5.0; r += 0.8) {
      const ringPointsCount = Math.floor(r * 40);
      for (let angle = 0; angle < Math.PI * 2; angle += (Math.PI * 2) / ringPointsCount) {
        const x = Math.cos(angle) * r;
        const y = Math.sin(angle) * r;
        // 高度随距离微调，模拟起伏的地面
        const z = -1.5 + Math.sin(r * 2) * 0.05;
        generatedPoints.push({
          x: x + (Math.random() - 0.5) * 0.02,
          y: y + (Math.random() - 0.5) * 0.02,
          z: z,
          intensity: 0.4
        });
      }
    }

    setOriginalPoints(generatedPoints);
    
    // 入场动效
    gsap.fromTo(containerRef.current,
      { opacity: 0, scale: 0.95 },
      { opacity: 1, scale: 1, duration: 0.5, ease: "power2.out" }
    );
  }, []);

  // 1.2. 跨模态 3D 历史标注数据物理自动加载回显机制
  useEffect(() => {
    if (!imageId) return;
    const loadLidarAnnotations = async () => {
      try {
        const res = await apiService.getLidarAnnotations(imageId);
        if (res && res.annotations && res.annotations.length > 0) {
          const ann = res.annotations[0];
          // 将 3D 框的中心坐标、宽高、偏航角写回到状态进行回显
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

  // 1.5. 高性能对接后端直通滤波与体素下采样算子，实现 3D 业务全链路闭环，防颤抖防爆卡防延迟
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
        }
      } catch (err) {
        console.error("Lidar pointcloud processing failed:", err);
      } finally {
        if (!isCancelled) {
          setIsProcessing(false);
        }
      }
    };
    
    // 200ms 防抖，当用户连续拖拽滑块时不会瞬间引发高频网络 IO
    const delayDebounce = setTimeout(() => {
      fetchProcessedPoints();
    }, 200);

    return () => {
      isCancelled = true;
      clearTimeout(delayDebounce);
    };
  }, [originalPoints, voxelSize, xMin, xMax, yMin, yMax, zMin, zMax]);

  // 2. 三维到二维投影变换数学逻辑
  const rotateX = (x, y, z, angle) => {
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    return { x, y: y * cos - z * sin, z: y * sin + z * cos };
  };

  const rotateZ = (x, y, z, angle) => {
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    return { x: x * cos - y * sin, y: x * sin + y * cos, z };
  };

  const projectPoint = (pt, width, height) => {
    // 1. 先进行雷达世界坐标系的视角矩阵变换 (第一视角旋转)
    // 先绕 Z 轴转(RotY)，再绕 X 轴转(RotX)
    let p = rotateZ(pt.x, pt.y, pt.z, rotY);
    p = rotateX(p.x, p.y, p.z, rotX);
    
    // 2. 透视投影公式
    const factor = zoom / (p.z + distance);
    const px = p.x * factor + width / 2;
    // 计算机 2D 坐标系的 Y 轴是向下的，所以在 3D 映射时反转
    const py = -p.y * factor + height / 2;
    
    return {
      x: px,
      y: py,
      depth: p.z, // 用作深度排序 (Z-buffer)
      visible: (p.z + distance) > 0.1
    };
  };

  // 3. 核心 Canvas 渲染机制
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const w = canvas.width;
    const h = canvas.height;

    // 清空画布并画暗夜渐变底色
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = '#0b0f17';
    ctx.fillRect(0, 0, w, h);

    // 画背景三维同心圆参考网格 (高度参考线)
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.03)';
    ctx.lineWidth = 1;
    for (let r = 1; r <= 5; r++) {
      ctx.beginPath();
      const circlePts = [];
      for (let theta = 0; theta < Math.PI * 2; theta += 0.1) {
        const cx = Math.cos(theta) * r;
        const cy = Math.sin(theta) * r;
        const proj = projectPoint({ x: cx, y: cy, z: -1.5 }, w, h);
        if (proj.visible) circlePts.push(proj);
      }
      if (circlePts.length > 0) {
        ctx.moveTo(circlePts[0].x, circlePts[0].y);
        for (let i = 1; i < circlePts.length; i++) {
          ctx.lineTo(circlePts[i].x, circlePts[i].y);
        }
        ctx.closePath();
        ctx.stroke();
      }
    }

    // A. 深度排序：把点云按 Z 深度降序排列，实现遮挡关系（从远到近绘制）
    const filteredPoints = points.map((pt, idx) => ({ pt, idx })).filter(item => {
      if (hideGround && groundIndices.has(item.idx)) {
        return false;
      }
      return true;
    }).map(item => item.pt);

    const projectedPoints = filteredPoints.map(pt => ({
      orig: pt,
      proj: projectPoint(pt, w, h)
    })).filter(item => item.proj.visible);

    projectedPoints.sort((a, b) => b.proj.depth - a.proj.depth);

    // B. 绘制激光点云
    projectedPoints.forEach(item => {
      const { x, y, depth } = item.proj;
      const intensity = item.orig.intensity;
      const zVal = item.orig.z;
      
      // 根据远近调节点的尺寸大小与透明度 (深度遮挡模拟)
      const size = Math.max(1, (1.8 - depth * 0.15) * 1.5);
      const alpha = Math.max(0.1, Math.min(1.0, (1.8 - depth * 0.12) * intensity));

      if (colorMode === 'depth') {
        // 根据到雷达传感器原点的物理三维欧氏距离计算空间透视着色 (0.5m-6m)
        const range = Math.sqrt(item.orig.x * item.orig.x + item.orig.y * item.orig.y + item.orig.z * item.orig.z);
        const R_min = 0.5;
        const R_max = 6.0;
        const t = Math.max(0, Math.min(1, (range - R_min) / (R_max - R_min)));
        // 近处红 (t=0, HSL=0) -> 中景黄 (t=0.25, HSL=60) -> 远景蓝 (t=1, HSL=240)
        const hue = t * 240;
        ctx.fillStyle = `hsla(${hue}, 100%, 55%, ${alpha})`;
      } else {
        // 根据高度 (z) 进行着色，模拟传统点云显示方式
        let rVal = 56, gVal = 189, bVal = 248; // 天蓝色默认
        if (zVal > -1.4) {
          rVal = 74; gVal = 222; bVal = 128;
        }
        if (zVal > -0.8) {
          rVal = 250; gVal = 204; bVal = 21;
        }
        if (zVal > 0.0) {
          rVal = 239; gVal = 68; bVal = 68;
        }
        ctx.fillStyle = `rgba(${rVal}, ${gVal}, ${bVal}, ${alpha})`;
      }

      ctx.beginPath();
      ctx.arc(x, y, size, 0, Math.PI * 2);
      ctx.fill();
    });

    // C. 绘制 3D 边界框 (3D BBox) 立体框架
    // 3D Bounding Box 的 8 个局部坐标顶点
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

    // 变换到世界坐标系（加上中心偏移并绕 Z 轴做 Yaw 偏航角旋转）
    const worldVertices = localVertices.map(v => {
      // 绕 Z 旋转
      const rotated = rotateZ(v.x, v.y, v.z, boxYaw);
      return {
        x: rotated.x + boxPos.x,
        y: rotated.y + boxPos.y,
        z: rotated.z + boxPos.z
      };
    });

    // 投影到 2D 视图
    const projBox = worldVertices.map(v => projectPoint(v, w, h));

    // 确定全部可见后，绘制 12 条框架线段
    if (projBox.every(v => v.visible)) {
      const drawEdge = (i, j, isDash = false) => {
        ctx.beginPath();
        ctx.moveTo(projBox[i].x, projBox[i].y);
        ctx.lineTo(projBox[j].x, projBox[j].y);
        if (isDash) {
          ctx.setLineDash([4, 4]);
        } else {
          ctx.setLineDash([]);
        }
        ctx.stroke();
      };

      // 绘制底面框架 (Neon Blue)
      ctx.strokeStyle = '#22d3ee';
      ctx.lineWidth = 2.5;
      drawEdge(0, 1); drawEdge(1, 2); drawEdge(2, 3); drawEdge(3, 0);

      // 绘制顶面框架 (虚线以示朝向与悬空感，Neon Violet)
      ctx.strokeStyle = '#a855f7';
      ctx.lineWidth = 2;
      drawEdge(4, 5, true); drawEdge(5, 6, true); drawEdge(6, 7, true); drawEdge(7, 4, true);

      // 绘制连接侧柱 (立体连线)
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.4)';
      ctx.lineWidth = 1.5;
      drawEdge(0, 4); drawEdge(1, 5); drawEdge(2, 6); drawEdge(3, 7);

      // 绘制车头方向主偏航指示箭头 (以示 3D 车头朝向)
      ctx.strokeStyle = '#f43f5e'; // 玫瑰红朝向箭头
      ctx.lineWidth = 3;
      // 箭头的起点是底面中心，终点是车头方向的中点
      const bottomCenterLocal = { x: 0, y: 0, z: -halfD };
      const bottomFrontLocal = { x: 0, y: halfH * 1.5, z: -halfD };
      
      const bottomCenterWorld = {
        x: rotateZ(bottomCenterLocal.x, bottomCenterLocal.y, bottomCenterLocal.z, boxYaw).x + boxPos.x,
        y: rotateZ(bottomCenterLocal.x, bottomCenterLocal.y, bottomCenterLocal.z, boxYaw).y + boxPos.y,
        z: rotateZ(bottomCenterLocal.x, bottomCenterLocal.y, bottomCenterLocal.z, boxYaw).z + boxPos.z
      };
      
      const bottomFrontWorld = {
        x: rotateZ(bottomFrontLocal.x, bottomFrontLocal.y, bottomFrontLocal.z, boxYaw).x + boxPos.x,
        y: rotateZ(bottomFrontLocal.x, bottomFrontLocal.y, bottomFrontLocal.z, boxYaw).y + boxPos.y,
        z: rotateZ(bottomFrontLocal.x, bottomFrontLocal.y, bottomFrontLocal.z, boxYaw).z + boxPos.z
      };

      const projCenter = projectPoint(bottomCenterWorld, w, h);
      const projFront = projectPoint(bottomFrontWorld, w, h);

      if (projCenter.visible && projFront.visible) {
        ctx.beginPath();
        ctx.moveTo(projCenter.x, projCenter.y);
        ctx.lineTo(projFront.x, projFront.y);
        ctx.setLineDash([]);
        ctx.stroke();
        
        // 绘制箭头尖角
        const angle = Math.atan2(projFront.y - projCenter.y, projFront.x - projCenter.x);
        ctx.beginPath();
        ctx.moveTo(projFront.x, projFront.y);
        ctx.lineTo(projFront.x - 12 * Math.cos(angle - Math.PI / 6), projFront.y - 12 * Math.sin(angle - Math.PI / 6));
        ctx.moveTo(projFront.x, projFront.y);
        ctx.lineTo(projFront.x - 12 * Math.cos(angle + Math.PI / 6), projFront.y - 12 * Math.sin(angle + Math.PI / 6));
        ctx.stroke();
      }
    }
  }, [points, rotX, rotY, zoom, distance, boxPos, boxSize, boxYaw, hideGround, colorMode, groundIndices]);

  // 4. 鼠标拖拽改变视角逻辑
  const handleMouseDown = (e) => {
    setIsDragging(true);
    dragStart.current = { x: e.clientX, y: e.clientY };
  };

  const handleMouseMove = (e) => {
    if (!isDragging) return;
    const dx = e.clientX - dragStart.current.x;
    const dy = e.clientY - dragStart.current.y;
    
    // 旋转变换角
    setRotY(prev => prev - dx * 0.007);
    setRotX(prev => Math.max(-Math.PI / 2 + 0.1, Math.min(Math.PI / 2 - 0.1, prev - dy * 0.007)));
    
    dragStart.current = { x: e.clientX, y: e.clientY };
  };

  const handleMouseUp = () => {
    setIsDragging(false);
  };

  const handleWheel = (e) => {
    e.preventDefault();
    setZoom(prev => Math.max(100, Math.min(800, prev - e.deltaY * 0.5)));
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
      // 避免与页面滚动冲突
      const keys = ['KeyW', 'KeyS', 'KeyA', 'KeyD', 'KeyQ', 'KeyE', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'];
      if (keys.includes(e.code)) {
        e.preventDefault();
      }
      
      const step = 0.05;
      if (e.code === 'KeyW') { // 沿世界 Y 轴平移 (前进)
        setBoxPos(p => ({ ...p, y: p.y + step }));
      } else if (e.code === 'KeyS') { // 沿世界 Y 轴平移 (后退)
        setBoxPos(p => ({ ...p, y: p.y - step }));
      } else if (e.code === 'KeyA') { // 沿世界 X 轴平移 (左移)
        setBoxPos(p => ({ ...p, x: p.x - step }));
      } else if (e.code === 'KeyD') { // 沿世界 X 轴平移 (右移)
        setBoxPos(p => ({ ...p, x: p.x + step }));
      } else if (e.code === 'KeyQ') { // 偏航角逆时针旋转
        setBoxYaw(y => y + 0.05);
      } else if (e.code === 'KeyE') { // 偏航角顺时针旋转
        setBoxYaw(y => y - 0.05);
      } else if (e.code === 'ArrowUp') { // 升高 3D 边界框
        setBoxPos(p => ({ ...p, z: p.z + step }));
      } else if (e.code === 'ArrowDown') { // 降低 3D 边界框
        setBoxPos(p => ({ ...p, z: p.z - step }));
      }
    };
    
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, []);

  return (
    <div ref={containerRef} className="flex-column gap-15" style={{ width: '100%' }}>
      <div className="flex-row justify-between align-center" style={{ padding: '0 5px' }}>
        <div className="flex-column">
          <span className="processor-canvas-title" style={{ fontSize: '15px', color: '#f3f4f6' }}>
            🛰️ 3D 激光点云交互视口 (WebGL PointCloud Context)
          </span>
          <span style={{ fontSize: '11px', color: 'rgba(255, 255, 255, 0.4)', marginTop: '2px' }}>
            鼠标左键拖拽旋转视角 | 滚轮缩放 | 键盘 <b>W/S/A/D</b> 平移 BBox，<b>Q/E</b> 旋转偏航角，<b>↑/↓</b> 调整高度
          </span>
        </div>
        <button
          onClick={() => {
            setRotX(0.5);
            setRotY(0.8);
            setZoom(300);
            setBoxPos({ x: 0.0, y: 0.0, z: -0.5 });
            setBoxYaw(0.3);
            showToast("已重置 3D 点云视角与边界框参数", "success");
          }}
          className="btn-secondary"
          style={{ padding: '4px 10px', fontSize: '11px', height: '24px' }}
        >
          🔄 重置视角
        </button>
      </div>

      <div className="flex-row gap-15" style={{ width: '100%', minHeight: '380px' }}>
        {/* 点云三维画布 */}
        <div 
          style={{
            flex: 1,
            position: 'relative',
            border: '1px solid rgba(255,255,255,0.08)',
            borderRadius: '12px',
            overflow: 'hidden',
            cursor: isDragging ? 'grabbing' : 'grab',
            backgroundColor: '#0b0f17'
          }}
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onMouseLeave={handleMouseUp}
          onWheel={handleWheel}
        >
          <canvas 
            ref={canvasRef} 
            width={640} 
            height={380} 
            style={{ width: '100%', height: '100%', display: 'block' }}
          />
          {/* 高科技 NumPy 高性能下采样 Loading 动画遮罩层 */}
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
              {/* 高科技环形微动动画 */}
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
              `}</style>
            </div>
          )}
          {/* 画布角落的高科技雷达指南针 */}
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
            border: '1px solid rgba(255,255,255,0.05)'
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
          gap: '15px'
        }}>
          <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#f3f4f6', borderBottom: '1px solid rgba(255,255,255,0.1)', paddingBottom: '8px' }}>
            立体边界框三维微调
          </span>
          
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
              style={{
                width: '100%',
                background: 'rgba(255,255,255,0.1)',
                height: '4px',
                borderRadius: '2px',
                outline: 'none',
                appearance: 'none',
                cursor: 'pointer'
              }}
            />
          </div>

          {/* 点云滤波与地面分割配置 */}
          <div className="flex-column gap-10" style={{ borderTop: '1px solid rgba(255,255,255,0.08)', paddingTop: '12px' }}>
            <span style={{ fontSize: '11px', fontWeight: 'bold', color: 'rgba(255,255,255,0.6)' }}>激光雷达点云滤波算子</span>
            
            {/* 隐藏地面开关 */}
            <div className="flex-row justify-between align-center" style={{ width: '100%' }}>
              <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>隐藏地面点 (RANSAC)</span>
              <label className="toggle-switch-label" style={{ display: 'flex', alignItems: 'center', cursor: 'pointer' }}>
                <input 
                  type="checkbox" 
                  checked={hideGround} 
                  onChange={(e) => {
                    setHideGround(e.target.checked);
                    showToast(e.target.checked ? "已开启 RANSAC 地面分割滤波" : "已恢复显示全部地平面点云", "info");
                  }} 
                  style={{ cursor: 'pointer' }}
                />
                <span style={{ fontSize: '10px', marginLeft: '6px', color: hideGround ? 'var(--accent-color)' : '#9ca3af' }}>
                  {hideGround ? '开启' : '关闭'}
                </span>
              </label>
            </div>

            {/* 着色模式选择 */}
            <div className="flex-row justify-between align-center" style={{ width: '100%' }}>
              <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>空间着色模式</span>
              <select 
                value={colorMode} 
                onChange={(e) => {
                  setColorMode(e.target.value);
                  showToast(`已切换至点云${e.target.value === 'depth' ? '透视距离' : '反射高度'}着色模式`, "info");
                }}
                className="input-field"
                style={{ width: '110px', padding: '2px 4px', fontSize: '10px', height: '22px', border: '1px solid rgba(255,255,255,0.1)', background: '#0b0f17', color: '#f3f4f6' }}
              >
                <option value="depth">距离深度(红~蓝)</option>
                <option value="height">物理高度(蓝~红)</option>
              </select>
            </div>
          </div>

          {/* 3.5 雷达点云高级精简算子参数动态调参 */}
          <div className="flex-column gap-10" style={{ borderTop: '1px solid rgba(255,255,255,0.08)', paddingTop: '12px' }}>
            <span style={{ fontSize: '11px', fontWeight: 'bold', color: 'rgba(255,255,255,0.6)' }}>雷达点云高级精简算子</span>
            
            {/* 体素下采样网格 */}
            <div className="flex-column gap-5">
              <div className="flex-row justify-between">
                <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>体素下采样 (Voxel)</span>
                <span style={{ fontSize: '11px', color: '#38bdf8', fontFamily: 'monospace' }}>{voxelSize.toFixed(2)}m</span>
              </div>
              <input
                type="range"
                min="0.01"
                max="0.40"
                step="0.01"
                value={voxelSize}
                onChange={(e) => setVoxelSize(parseFloat(e.target.value))}
                style={{
                  width: '100%',
                  background: 'rgba(255,255,255,0.1)',
                  height: '4px',
                  borderRadius: '2px',
                  outline: 'none',
                  appearance: 'none',
                  cursor: 'pointer'
                }}
              />
            </div>

            {/* X 轴过滤范围 */}
            <div className="flex-column gap-5">
              <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>X 轴裁剪范围 (m)</span>
              <div className="flex-row gap-5 align-center">
                <input
                  type="number"
                  step="0.5"
                  value={xMin}
                  onChange={(e) => setXMin(parseFloat(e.target.value) || -5.0)}
                  className="input-field"
                  style={{ width: '45%', padding: '2px 4px', fontSize: '10px', textAlign: 'center', height: '22px', background: '#0b0f17', border: '1px solid rgba(255,255,255,0.08)', color: '#f3f4f6' }}
                />
                <span style={{ color: 'rgba(255,255,255,0.3)', fontSize: '10px' }}>至</span>
                <input
                  type="number"
                  step="0.5"
                  value={xMax}
                  onChange={(e) => setXMax(parseFloat(e.target.value) || 5.0)}
                  className="input-field"
                  style={{ width: '45%', padding: '2px 4px', fontSize: '10px', textAlign: 'center', height: '22px', background: '#0b0f17', border: '1px solid rgba(255,255,255,0.08)', color: '#f3f4f6' }}
                />
              </div>
            </div>

            {/* Z 轴过滤范围 */}
            <div className="flex-column gap-5">
              <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>Z 轴裁剪范围 (m)</span>
              <div className="flex-row gap-5 align-center">
                <input
                  type="number"
                  step="0.5"
                  value={zMin}
                  onChange={(e) => setZMin(parseFloat(e.target.value) || -3.0)}
                  className="input-field"
                  style={{ width: '45%', padding: '2px 4px', fontSize: '10px', textAlign: 'center', height: '22px', background: '#0b0f17', border: '1px solid rgba(255,255,255,0.08)', color: '#f3f4f6' }}
                />
                <span style={{ color: 'rgba(255,255,255,0.3)', fontSize: '10px' }}>至</span>
                <input
                  type="number"
                  step="0.5"
                  value={zMax}
                  onChange={(e) => setZMax(parseFloat(e.target.value) || 3.0)}
                  className="input-field"
                  style={{ width: '45%', padding: '2px 4px', fontSize: '10px', textAlign: 'center', height: '22px', background: '#0b0f17', border: '1px solid rgba(255,255,255,0.08)', color: '#f3f4f6' }}
                />
              </div>
            </div>
          </div>

          {/* 相机与雷达跨模态联合对齐标定微调 HUD 面板 */}
          <div className="flex-column gap-10" style={{ borderTop: '1px solid rgba(255,255,255,0.08)', paddingTop: '12px' }}>
            <button
              onClick={() => setShowCalibPanel(!showCalibPanel)}
              className="btn-secondary"
              style={{ 
                width: '100%', 
                fontSize: '11px', 
                padding: '4px', 
                height: '24px', 
                display: 'flex', 
                alignItems: 'center', 
                justifyContent: 'center', 
                gap: '5px',
                background: 'rgba(168,85,247,0.1)',
                border: '1px solid rgba(168,85,247,0.2)',
                borderRadius: '4px',
                color: '#e9d5ff',
                cursor: 'pointer',
                transition: 'all 0.2s'
              }}
            >
              {showCalibPanel ? '▲ 折叠标定微调 HUD' : '▼ 展开标定微调 HUD'}
            </button>

            {showCalibPanel && (
              <div 
                ref={calibPanelRef}
                className="flex-column gap-10" 
                style={{ 
                  overflow: 'hidden',
                  background: 'rgba(15, 23, 42, 0.75)',
                  backdropFilter: 'blur(12px)',
                  WebkitBackdropFilter: 'blur(12px)',
                  border: '1px solid rgba(168, 85, 247, 0.2)',
                  borderRadius: '6px',
                  padding: '10px',
                  boxShadow: '0 8px 32px 0 rgba(0, 0, 0, 0.4)',
                  marginTop: '4px'
                }}
              >
                {/* 俯仰角 pitch */}
                <div className="flex-column gap-5">
                  <div className="flex-row justify-between">
                    <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>相机安装俯角 Pitch</span>
                    <span style={{ fontSize: '11px', color: '#a855f7', fontFamily: 'monospace' }}>{calibration.pitch.toFixed(1)}°</span>
                  </div>
                  <input
                    type="range"
                    min="0.0"
                    max="45.0"
                    step="0.5"
                    value={calibration.pitch}
                    onChange={(e) => setCalibration(c => ({ ...c, pitch: parseFloat(e.target.value) }))}
                    style={{
                      width: '100%',
                      background: 'rgba(255,255,255,0.1)',
                      height: '4px',
                      borderRadius: '2px',
                      outline: 'none',
                      appearance: 'none',
                      cursor: 'pointer'
                    }}
                  />
                </div>

                {/* 外参平移 T.y */}
                <div className="flex-column gap-5">
                  <div className="flex-row justify-between">
                    <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>外参平移 T.y (前后)</span>
                    <span style={{ fontSize: '11px', color: '#a855f7', fontFamily: 'monospace' }}>{calibration.T.y.toFixed(2)}m</span>
                  </div>
                  <input
                    type="range"
                    min="-2.0"
                    max="2.0"
                    step="0.05"
                    value={calibration.T.y}
                    onChange={(e) => setCalibration(c => ({
                      ...c,
                      T: { ...c.T, y: parseFloat(e.target.value) }
                    }))}
                    style={{
                      width: '100%',
                      background: 'rgba(255,255,255,0.1)',
                      height: '4px',
                      borderRadius: '2px',
                      outline: 'none',
                      appearance: 'none',
                      cursor: 'pointer'
                    }}
                  />
                </div>

                {/* 外参平移 T.z */}
                <div className="flex-column gap-5">
                  <div className="flex-row justify-between">
                    <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>外参平移 T.z (高低)</span>
                    <span style={{ fontSize: '11px', color: '#a855f7', fontFamily: 'monospace' }}>{calibration.T.z.toFixed(2)}m</span>
                  </div>
                  <input
                    type="range"
                    min="-2.0"
                    max="2.0"
                    step="0.05"
                    value={calibration.T.z}
                    onChange={(e) => setCalibration(c => ({
                      ...c,
                      T: { ...c.T, z: parseFloat(e.target.value) }
                    }))}
                    style={{
                      width: '100%',
                      background: 'rgba(255,255,255,0.1)',
                      height: '4px',
                      borderRadius: '2px',
                      outline: 'none',
                      appearance: 'none',
                      cursor: 'pointer'
                    }}
                  />
                </div>

                <button
                  onClick={handleSaveCalibrationSettings}
                  disabled={isSavingCalibration}
                  className="btn-primary"
                  style={{ width: '100%', fontSize: '10px', padding: '4px', height: '22px', background: 'rgba(168,85,247,0.2)', border: '1px solid #a855f7', color: '#f3f4f6' }}
                >
                  {isSavingCalibration ? '💾 保存中...' : '💾 保存联合标定配置'}
                </button>
              </div>
            )}
          </div>

          <div style={{ marginTop: 'auto', display: 'flex', flexDirection: 'column', gap: '8px' }}>
            <div style={{ fontSize: '10px', color: 'rgba(255,255,255,0.35)', lineHeight: '1.4' }}>
              ℹ️ 3D Lidar Bbox 偏航角决定了物体的真实行驶指向朝向，红色箭头指示其前方（Front Face）。
            </div>
            <button
              onClick={handleSave3DBox}
              className="btn-primary"
              style={{ width: '100%', fontSize: '12px', padding: '6px' }}
            >
              💾 保存 3D 边界框
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
