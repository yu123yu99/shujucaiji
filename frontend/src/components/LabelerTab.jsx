import React, { useState, useEffect, useRef } from 'react';
import { apiService } from '../services/api';
import { checkSelfIntersection } from '../utils/geometry';
import LabelerCanvas from './LabelerCanvas';
import ApiConfigModal from './ApiConfigModal';
import AssetSidebar from './AssetSidebar';
import LidarPoint3DViewer from './LidarPoint3DViewer';
import { projectLidarToCamera, projectCameraToLidar } from './calibration';
import '../App.css';

/**
 * 智能标定主标签页 Container 组件
 * 遵循 SOLID 原则，将原臃肿的代码拆分为高内聚的子组件，主组件专注于状态分发与业务流程控制
 */
export default function LabelerTab({ 
  selectedImage, 
  images = [], 
  onNavigateImage, 
  onLabelSaved,
  showToast,
  showAlert,
  showConfirm,
  showPrompt
}) {
  const [taskType, setTaskType] = useState('classification'); // 'classification' or 'detection' or 'segmentation'
  const [classLabel, setClassLabel] = useState('');          // 图像分类标签

  // 标定配置状态及一键保存功能
  const [calibration, setCalibration] = useState({
    T: { x: 0.0, y: 0.3, z: -0.8 },
    pitch: 12.0,
    K: { fx: 520, fy: 520, cx: 320, cy: 240 },
    groundZ: -1.5
  });
  const [showCalibPanel, setShowCalibPanel] = useState(false); // 是否展开标定微调 HUD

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
  const [username] = useState(() => {
    const saved = localStorage.getItem('labeler_username');
    if (saved) return saved;
    const generated = 'user_' + Math.random().toString(36).substring(2, 8);
    localStorage.setItem('labeler_username', generated);
    return generated;
  });
  const [isReadOnly, setIsReadOnly] = useState(false);
  const [lockedByUser, setLockedByUser] = useState(null);
  
  // 图像切片金字塔瓦片缓存及加载器
  const tileCacheRef = useRef({});
  const getTileImage = (imageId, z, x, y) => {
    const key = `${imageId}_${z}_${x}_${y}`;
    if (tileCacheRef.current[key]) {
      return tileCacheRef.current[key];
    }
    const tileImg = new Image();
    tileImg.src = `/api/images/${imageId}/tile/${z}/${x}/${y}`;
    tileImg.onload = () => {
      drawCanvas();
    };
    tileCacheRef.current[key] = tileImg;
    return tileImg;
  };
  
  // 目标检测/实例分割标注列表: [{ label: 'dog', box: [ymin, xmin, ymax, xmax], polygon: [[x, y], ...], is_ai: false, confidence: 1.0 }]
  const [bboxes, setBboxes] = useState([]);
  const [minConfidence, setMinConfidence] = useState(0.0); // AI 预标注最小置信度过滤门限
  const [showKeyboardHelp, setShowKeyboardHelp] = useState(false); // 快捷键速查面板折叠控制
  const [activeBoxLabel, setActiveBoxLabel] = useState('');   // 当前画好的框填写的标签
  const [polygonPoints, setPolygonPoints] = useState([]);     // 实例分割绘制中的多边形顶点 [{x, y}]
  const [isSemiAuto, setIsSemiAuto] = useState(false);
  const [semiAutoMode, setSemiAutoMode] = useState('bbox');   // 'bbox' or 'clicks'
  const [semiAutoClicks, setSemiAutoClicks] = useState([]);   // [{ x: float, y: float, is_foreground: boolean }]

  // 高级画布视图变焦与拖拽状态管理器
  const [zoom, setZoom] = useState(1.0);
  const [panOffset, setPanOffset] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const [lastPanPos, setLastPanPos] = useState({ x: 0, y: 0 });

  // 物理阻尼惯性 Lerp 缓动控制器 Refs
  const targetZoomRef = useRef(1.0);
  const targetPanOffsetRef = useRef({ x: 0, y: 0 });
  const velocityRef = useRef({ x: 0, y: 0 });
  const isPanningRef = useRef(false);

  // 视口空间到物理图像空间的逆坐标转换，用于在任意缩放平移下保持高精度锚定
  const getUntransformedPos = (x, y) => {
    const canvas = canvasRef.current;
    if (!canvas) return { x, y };
    const cx = canvas.width / 2;
    const cy = canvas.height / 2;
    return {
      x: (x - panOffset.x - cx) / zoom + cx,
      y: (y - panOffset.y - cy) / zoom + cy
    };
  };

  // 运行后台半自动前景分割 GrabCut
  const runGrabCutInteraction = async (bbox, clicks) => {
    if (!selectedImage) return;
    try {
      showToast("正在运行后台半自动前景分割...", "info");
      const res = await apiService.grabcutInteract(selectedImage.id, bbox, clicks);
      if (res.status === 'success' && res.polygons && res.polygons.length > 0) {
        const canvas = canvasRef.current;
        const img = imageRef.current;
        const scale = Math.min(canvas.width / img.naturalWidth, canvas.height / img.naturalHeight);
        const xOffset = (canvas.width - img.naturalWidth * scale) / 2;
        const yOffset = (canvas.height - img.naturalHeight * scale) / 2;
        
        // 还原为图像上的物理视口坐标以供渲染和闭合
        const restoredPoints = res.polygons[0].map(pt => ({
          x: pt[0] * (img.naturalWidth * scale) + xOffset,
          y: pt[1] * (img.naturalHeight * scale) + yOffset
        }));
        setPolygonPoints(restoredPoints);
        showToast("前景语义轮廓已提取成功，按 Enter 键或双击即可确认生成标注框！", "success");
      } else {
        showToast("未检测到有效前景轮廓，请调整选区或点击点。", "warning");
      }
    } catch (err) {
      showToast(`分割失败: ${err.message}`, "error");
    }
  };
  
  // 弹窗状态与各提供商的密钥配置状态
  const [showConfigModal, setShowConfigModal] = useState(false);
  const [apiConfig, setApiConfig] = useState({
    openai_key: '', openai_url: '', openai_model: '',
    claude_key: '', claude_url: '', claude_model: '',
    domestic_key: '', domestic_url: '', domestic_model: ''
  });
  const [saveConfigLoading, setSaveConfigLoading] = useState(false);

  const loadApiSettings = async () => {
    try {
      const data = await apiService.getApiSettings();
      setApiConfig({
        openai_key: data.openai.api_key || '',
        openai_url: data.openai.base_url || '',
        openai_model: data.openai.model_name || '',
        
        claude_key: data.claude.api_key || '',
        claude_url: data.claude.base_url || '',
        claude_model: data.claude.model_name || '',
        
        domestic_key: data.domestic.api_key || '',
        domestic_url: data.domestic.base_url || '',
        domestic_model: data.domestic.model_name || ''
      });
    } catch (err) {
      console.error("加载云端 API 密钥配置失败:", err);
    }
  };

  const handleSaveApiSettings = async (e) => {
    e.preventDefault();
    setSaveConfigLoading(true);
    try {
      await apiService.saveApiSettings(apiConfig);
      showToast("云端 API 配置已成功持久化并应用到 api_keys.yaml！", "success");
      setShowConfigModal(false);
    } catch (err) {
      showToast(`保存失败: ${err.message}`, "error");
    } finally {
      setSaveConfigLoading(false);
    }
  };

  // AI 预标注配置
  const [modelSource, setModelSource] = useState('api');      // 'api', 'onnx', 'pytorch'
  const [modelPath, setModelPath] = useState('data/models/yolov8n.onnx');
  const [backbone, setBackbone] = useState('resnet50');
  const [apiProvider, setApiProvider] = useState('domestic');
  const [aiLoading, setAiLoading] = useState(false);
  const [hoverPos, setHoverPos] = useState(null);
  const [modelsList, setModelsList] = useState([]);

  // 自动从后台模型库加载权重文件
  useEffect(() => {
    const loadModels = async () => {
      try {
        const list = await apiService.getModels();
        setModelsList(list);
        if (list.length > 0) {
          const onnxModels = list.filter(m => m.filename.endsWith('.onnx'));
          const pthModels = list.filter(m => m.filename.endsWith('.pth') || m.filename.endsWith('.pt'));
          if (modelSource === 'onnx' && onnxModels.length > 0) {
            setModelPath(onnxModels[0].local_path);
          } else if (modelSource === 'pytorch' && pthModels.length > 0) {
            setModelPath(pthModels[0].local_path);
          }
        }
      } catch (err) {
        console.error("加载模型文件列表失败:", err);
      }
    };
    loadModels();
  }, [modelSource]);
  
  // 3D 联合标定框参数共享状态
  const [boxPos, setBoxPos] = useState({ x: 0.0, y: 0.0, z: -0.5 });
  const [boxSize, setBoxSize] = useState({ w: 1.2, h: 2.2, d: 1.5 });
  const [boxYaw, setBoxYaw] = useState(0.3);

  // Canvas 相关 Ref
  const canvasRef = useRef(null);
  const offscreenCanvasRef = useRef(null);
  const lastStaticKeyRef = useRef("");
  const imageRef = useRef(null);
  const [imgLoaded, setImgLoaded] = useState(false);
  const [isDrawing, setIsDrawing] = useState(false);
  const [startPos, setStartPos] = useState({ x: 0, y: 0 });
  const [currentPos, setCurrentPos] = useState({ x: 0, y: 0 });
  const [rippleAnimVal, setRippleAnimVal] = useState(0); // 涟漪脉冲动效计数器
  
  // 涟漪微动画定时器
  useEffect(() => {
    let animId;
    const animate = () => {
      setRippleAnimVal(prev => (prev + 0.05) % 1);
      animId = requestAnimationFrame(animate);
    };
    if (taskType === 'segmentation' && polygonPoints.length > 0) {
      animId = requestAnimationFrame(animate);
    }
    return () => cancelAnimationFrame(animId);
  }, [polygonPoints, taskType]);

  useEffect(() => {
    const handleKeyDown = (e) => {
      // 规避打字冲突：若正在输入，则不拦截键盘事件
      if (
        document.activeElement.tagName === 'INPUT' || 
        document.activeElement.tagName === 'TEXTAREA' ||
        document.activeElement.getAttribute('contenteditable') === 'true'
      ) {
        return;
      }
      
      const key = e.key.toLowerCase();
      
      // 1. Space 保存当前标注
      if (e.key === ' ' || e.code === 'Space') {
        e.preventDefault();
        handleSave();
      }
      
      // 2. A / D 或 左右方向键 切换图片
      if (key === 'a' || e.key === 'ArrowLeft') {
        e.preventDefault();
        handlePrevImage();
      }
      if (key === 'd' || e.key === 'ArrowRight') {
        e.preventDefault();
        handleNextImage();
      }
      
      // 3. Ctrl + Z 撤销
      if ((e.ctrlKey || e.metaKey) && key === 'z') {
        e.preventDefault();
        if (taskType === 'segmentation') {
          if (polygonPoints.length > 0) {
            setPolygonPoints(prev => prev.slice(0, -1));
            showToast("已撤销上一个多边形顶点", "info");
          } else if (bboxes.length > 0) {
            setBboxes(prev => prev.slice(0, -1));
            showToast("已撤销上一个标注多边形", "info");
          }
        } else if (taskType === 'detection') {
          if (bboxes.length > 0) {
            setBboxes(prev => prev.slice(0, -1));
            showToast("已撤销上一个矩形标注框", "info");
          }
        }
      }
      
      // 4. Tab 快速循环切换类别标签
      if (e.key === 'Tab') {
        e.preventDefault();
        const commonClasses = ['person', 'car', 'dog', 'cat', 'bicycle', 'truck', 'face', 'text', 'box'];
        
        if (taskType === 'classification') {
          const currentIndex = commonClasses.indexOf(classLabel);
          const nextIndex = (currentIndex + 1) % commonClasses.length;
          setClassLabel(commonClasses[nextIndex]);
          showToast(`当前分类类别切换为: ${commonClasses[nextIndex]}`, "info");
        } else {
          const currentIndex = commonClasses.indexOf(activeBoxLabel);
          const nextIndex = (currentIndex + 1) % commonClasses.length;
          setActiveBoxLabel(commonClasses[nextIndex]);
          showToast(`画框默认类别切换为: ${commonClasses[nextIndex]}`, "info");
        }
      }
    };
    
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [
    selectedImage, 
    taskType, 
    classLabel, 
    activeBoxLabel, 
    polygonPoints, 
    bboxes, 
    images
  ]);

  // 载入图片已有的标注数据并同步锁定该图片资源
  useEffect(() => {
    if (!selectedImage) return;
    setImgLoaded(false);
    tileCacheRef.current = {};
    setBboxes([]);
    setClassLabel('');
    setPolygonPoints([]);
    setZoom(1.0);
    setPanOffset({ x: 0, y: 0 });
    targetZoomRef.current = 1.0;
    targetPanOffsetRef.current = { x: 0, y: 0 };
    velocityRef.current = { x: 0, y: 0 };
    setIsPanning(false);
    setIsReadOnly(false);
    setLockedByUser(null);
    
    const activeImageId = selectedImage.id;
    const currentTaskType = taskType; // 缓存当前的标注任务类型以做锁隔离
    
    const initializeLockAndFetch = async () => {
      try {
        // 尝试对本图片在此任务类别维度上进行多人细粒度并发锁定，不干涉其它协作人员其它标定图层
        await apiService.lockImage(activeImageId, username, currentTaskType);
      } catch (err) {
        setIsReadOnly(true);
        try {
          const status = await apiService.getImageLockStatus(activeImageId, currentTaskType);
          setLockedByUser(status.locked_by);
          showToast(`⚠️ 本图片 ${currentTaskType} 标定类别已被 [${status.locked_by}] 锁定！您处于只读预览状态。`, "warning");
        } catch (_) {
          showToast(`⚠️ 本图片 ${currentTaskType} 标定类别已被其他协作用户锁定。`, "warning");
        }
      }
      
      try {
        const data = await apiService.getImageDetails(activeImageId);
        const annotations = data.annotations || [];
        
        if (annotations.length > 0) {
          const type = annotations[0].annotation_type;
          setTaskType(type);
          
          if (type === 'classification') {
            setClassLabel(annotations[0].label);
          } else {
            setBboxes(annotations.map(ann => ({
              label: ann.label,
              box: ann.box, // [ymin, xmin, ymax, xmax]
              polygon: ann.polygon || null,
              is_ai: ann.is_ai_prelabeled === 1
            })));
          }
        }
      } catch (err) {
        console.error("加载已存标注出错:", err);
      }
    };
    
    initializeLockAndFetch();
    
    // 清除函数：当用户切走或卸载组件时，自动在后台解除该任务类别的细粒度独占锁
    return () => {
      apiService.unlockImage(activeImageId, username, currentTaskType).catch(err => {
        console.warn("自动解锁图片失败:", err);
      });
    };
  }, [selectedImage, username]);

  // 绘制 Canvas 核心渲染 (离屏双缓冲技术，交互帧率达 60FPS)
  const drawCanvas = () => {
    const canvas = canvasRef.current;
    if (!canvas || !imgLoaded || !imageRef.current) return;
    const ctx = canvas.getContext('2d');
    const img = imageRef.current;

    // 1. 初始化离屏缓冲画布并保持大小同步
    if (!offscreenCanvasRef.current && typeof document !== 'undefined') {
      offscreenCanvasRef.current = document.createElement('canvas');
    }
    const offscreenCanvas = offscreenCanvasRef.current;
    if (offscreenCanvas) {
      if (offscreenCanvas.width !== canvas.width || offscreenCanvas.height !== canvas.height) {
        offscreenCanvas.width = canvas.width;
        offscreenCanvas.height = canvas.height;
        // 重置 key 以强刷
        lastStaticKeyRef.current = "";
      }
    }
    
    // 2. 检查静态缓存状态 key 决定是否重绘静态离屏层
    const currentStaticKey = `${selectedImage?.id}_${zoom}_${panOffset.x}_${panOffset.y}_${bboxes.length}_${minConfidence}_${canvas.width}_${canvas.height}`;
    const offCtx = offscreenCanvas ? offscreenCanvas.getContext('2d') : ctx;

    if (offscreenCanvas && lastStaticKeyRef.current !== currentStaticKey) {
      // A. 清屏与背景绘制
      offCtx.clearRect(0, 0, offscreenCanvas.width, offscreenCanvas.height);
      offCtx.fillStyle = '#06080d';
      offCtx.fillRect(0, 0, offscreenCanvas.width, offscreenCanvas.height);
      
      // B. 绘制网格线
      offCtx.strokeStyle = 'rgba(16, 185, 129, 0.03)';
      offCtx.lineWidth = 1;
      for (let i = 0; i < offscreenCanvas.width; i += 30) {
        offCtx.beginPath(); offCtx.moveTo(i, 0); offCtx.lineTo(i, offscreenCanvas.height); offCtx.stroke();
      }
      for (let j = 0; j < offscreenCanvas.height; j += 30) {
        offCtx.beginPath(); offCtx.moveTo(0, j); offCtx.lineTo(offscreenCanvas.width, j); offCtx.stroke();
      }
      
      // C. 应用平移缩放变换
      offCtx.save();
      const cx = offscreenCanvas.width / 2;
      const cy = offscreenCanvas.height / 2;
      offCtx.translate(panOffset.x, panOffset.y);
      offCtx.translate(cx, cy);
      offCtx.scale(zoom, zoom);
      offCtx.translate(-cx, -cy);
      
      // D. 计算自适应尺度并绘制底图
      const scale = Math.min(offscreenCanvas.width / img.naturalWidth, offscreenCanvas.height / img.naturalHeight);
      const xOffset = (offscreenCanvas.width - img.naturalWidth * scale) / 2;
      const yOffset = (offscreenCanvas.height - img.naturalHeight * scale) / 2;
      
      const isLargeImage = img.naturalWidth > 2048 || img.naturalHeight > 2048;
      if (isLargeImage) {
        const tile_size = 256;
        const z = Math.max(0, Math.min(4, Math.ceil(Math.log2(1 / zoom)))); 
        const stepScale = 2 ** z;
        
        const lt = getUntransformedPos(0, 0);
        const rb = getUntransformedPos(canvas.width, canvas.height);
        
        const W = img.naturalWidth;
        const H = img.naturalHeight;
        const X_min = Math.max(0, (lt.x - xOffset) / scale);
        const Y_min = Math.max(0, (lt.y - yOffset) / scale);
        const X_max = Math.min(W, (rb.x - xOffset) / scale);
        const Y_max = Math.min(H, (rb.y - yOffset) / scale);
        
        const x_z_min = X_min / stepScale;
        const y_z_min = Y_min / stepScale;
        const x_z_max = X_max / stepScale;
        const y_z_max = Y_max / stepScale;
        
        const W_z = W / stepScale;
        const H_z = H / stepScale;
        const cols = Math.ceil(W_z / tile_size);
        const rows = Math.ceil(H_z / tile_size);
        
        const col_start = Math.max(0, Math.floor(x_z_min / tile_size));
        const col_end = Math.min(cols - 1, Math.floor(x_z_max / tile_size));
        const row_start = Math.max(0, Math.floor(y_z_min / tile_size));
        const row_end = Math.min(rows - 1, Math.floor(y_z_max / tile_size));
        
        for (let r = row_start; r <= row_end; r++) {
          for (let c = col_start; c <= col_end; c++) {
            const tileImg = getTileImage(selectedImage.id, z, c, r);
            const X_tile_canvas = (c * tile_size * stepScale) * scale + xOffset;
            const Y_tile_canvas = (r * tile_size * stepScale) * scale + yOffset;
            const W_tile_canvas = (tile_size * stepScale) * scale;
            const H_tile_canvas = (tile_size * stepScale) * scale;
            
            if (tileImg.complete && tileImg.naturalWidth > 0) {
              offCtx.drawImage(tileImg, X_tile_canvas, Y_tile_canvas, W_tile_canvas, H_tile_canvas);
            } else {
              offCtx.fillStyle = 'rgba(16, 185, 129, 0.08)';
              offCtx.fillRect(X_tile_canvas, Y_tile_canvas, W_tile_canvas, H_tile_canvas);
            }
          }
        }
      } else {
        offCtx.drawImage(img, xOffset, yOffset, img.naturalWidth * scale, img.naturalHeight * scale);
      }
      
      // E. 渲染已锁定的所有标注（过滤掉低置信度的 AI 预标注）
      bboxes.forEach((bbox, idx) => {
        if (bbox.is_ai && bbox.confidence !== undefined && bbox.confidence < minConfidence) {
          return;
        }
        const [ymin, xmin, ymax, xmax] = bbox.box;
        const bx = xmin * (img.naturalWidth * scale) + xOffset;
        const by = ymin * (img.naturalHeight * scale) + yOffset;
        const bw = (xmax - xmin) * (img.naturalWidth * scale);
        const bh = (ymax - ymin) * (img.naturalHeight * scale);
        
        const breatheIntensity = 4 + Math.sin(Date.now() / 250) * 3;
        
        if (bbox.polygon && bbox.polygon.length > 0) {
          offCtx.shadowBlur = breatheIntensity;
          offCtx.shadowColor = bbox.is_ai ? 'rgba(239, 68, 68, 0.8)' : 'rgba(168, 85, 247, 0.8)';
          offCtx.beginPath();
          bbox.polygon.forEach((pt, i) => {
            const px = pt[0] * (img.naturalWidth * scale) + xOffset;
            const py = pt[1] * (img.naturalHeight * scale) + yOffset;
            if (i === 0) offCtx.moveTo(px, py);
            else offCtx.lineTo(px, py);
          });
          offCtx.closePath();
          offCtx.strokeStyle = bbox.is_ai ? 'rgba(239, 68, 68, 0.8)' : 'rgba(168, 85, 247, 0.8)';
          offCtx.lineWidth = 2.0 / zoom;
          offCtx.stroke();
          offCtx.shadowBlur = 0;
          offCtx.fillStyle = bbox.is_ai ? 'rgba(239, 68, 68, 0.15)' : 'rgba(168, 85, 247, 0.15)';
          offCtx.fill();
          
          const labelX = Math.min(...bbox.polygon.map(pt => pt[0] * (img.naturalWidth * scale) + xOffset));
          const labelY = Math.min(...bbox.polygon.map(pt => pt[1] * (img.naturalHeight * scale) + yOffset));
          offCtx.fillStyle = bbox.is_ai ? '#ef4444' : '#a855f7';
          offCtx.font = `bold ${Math.max(10, 12 / zoom)}px sans-serif`;
          offCtx.fillText(`${bbox.label} [${idx + 1}]`, labelX + 5, labelY + 16);
        } else {
          offCtx.shadowBlur = breatheIntensity;
          offCtx.shadowColor = bbox.is_ai ? 'rgba(239, 68, 68, 0.8)' : 'rgba(99, 102, 241, 0.8)';
          offCtx.strokeStyle = bbox.is_ai ? '#ef4444' : '#6366f1';
          offCtx.lineWidth = 2.0 / zoom;
          offCtx.strokeRect(bx, by, bw, bh);
          offCtx.shadowBlur = 0;
          offCtx.fillStyle = bbox.is_ai ? 'rgba(239, 68, 68, 0.1)' : 'rgba(99, 102, 241, 0.1)';
          offCtx.fillRect(bx, by, bw, bh);
          offCtx.fillStyle = bbox.is_ai ? '#ef4444' : '#6366f1';
          offCtx.font = `bold ${Math.max(10, 12 / zoom)}px sans-serif`;
          offCtx.fillText(`${bbox.label} [${idx + 1}]`, bx + 5, by + 16);
        }
      });
      
      offCtx.restore();
      lastStaticKeyRef.current = currentStaticKey;
    }

    // 3. 将离屏静态层缓冲区极其高效地一次性复制到主屏幕 Canvas
    if (offscreenCanvas && offCtx !== ctx) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(offscreenCanvas, 0, 0);
    }

    // 4. 在前台主 ctx 上，以同样的缩放平移矩阵绘制高频响应的动态交互层
    ctx.save();
    const cx = canvas.width / 2;
    const cy = canvas.height / 2;
    ctx.translate(panOffset.x, panOffset.y);
    ctx.translate(cx, cy);
    ctx.scale(zoom, zoom);
    ctx.translate(-cx, -cy);

    const scale = Math.min(canvas.width / img.naturalWidth, canvas.height / img.naturalHeight);
    const xOffset = (canvas.width - img.naturalWidth * scale) / 2;
    const yOffset = (canvas.height - img.naturalHeight * scale) / 2;


    // 渲染 GrabCut 交互点击种子点
    if (taskType === 'segmentation' && isSemiAuto && semiAutoClicks.length > 0) {
      semiAutoClicks.forEach((click) => {
        const cx = click.x * (img.naturalWidth * scale) + xOffset;
        const cy = click.y * (img.naturalHeight * scale) + yOffset;
        
        ctx.beginPath();
        ctx.arc(cx, cy, 6 / zoom, 0, 2 * Math.PI);
        ctx.fillStyle = click.is_foreground ? '#10b981' : '#ef4444';
        ctx.fill();
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1.5 / zoom;
        ctx.stroke();
        
        ctx.beginPath();
        ctx.arc(cx, cy, (6 + rippleAnimVal * 10) / zoom, 0, 2 * Math.PI);
        ctx.strokeStyle = click.is_foreground ? `rgba(16,185,129,${1 - rippleAnimVal})` : `rgba(239,68,68,${1 - rippleAnimVal})`;
        ctx.lineWidth = 1 / zoom;
        ctx.stroke();
      });
    }
    
    // 绘制正在拖拽的临时框
    if (taskType === 'detection' && isDrawing) {
      ctx.strokeStyle = '#a855f7';
      ctx.lineWidth = 1.5 / zoom;
      ctx.setLineDash([4, 4]);
      ctx.strokeRect(startPos.x, startPos.y, currentPos.x - startPos.x, currentPos.y - startPos.y);
      ctx.setLineDash([]);
    }
    
    // 绘制正在描点的临时多边形
    if (taskType === 'segmentation' && polygonPoints.length > 0) {
      ctx.beginPath();
      polygonPoints.forEach((pt, i) => {
        if (i === 0) {
          ctx.moveTo(pt.x, pt.y);
        } else {
          ctx.lineTo(pt.x, pt.y);
        }
      });
      
      // 绘制悬浮指向鼠标的虚线
      ctx.lineTo(currentPos.x, currentPos.y);
      
      const tempPts = [...polygonPoints, currentPos];
      const isCurrentSelfIntersecting = checkSelfIntersection(tempPts);
      ctx.strokeStyle = isCurrentSelfIntersecting ? '#ef4444' : '#a855f7';
      ctx.lineWidth = 1.5 / zoom;
      ctx.setLineDash([4, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
      
      // 顶点绘制
      polygonPoints.forEach((pt, i) => {
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 4 / zoom, 0, 2 * Math.PI); // 自适应大小
        ctx.fillStyle = isCurrentSelfIntersecting ? '#ef4444' : (i === 0 ? '#ef4444' : '#a855f7');
        ctx.fill();
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1 / zoom;
        ctx.stroke();
        
        // 针对起点首点渲染科技感的呼吸涟漪
        if (i === 0) {
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, (4 + rippleAnimVal * 12) / zoom, 0, 2 * Math.PI);
          ctx.strokeStyle = isCurrentSelfIntersecting ? `rgba(239,68,68,${1 - rippleAnimVal})` : `rgba(168,85,247,${1 - rippleAnimVal})`;
          ctx.lineWidth = 1.5 / zoom;
          ctx.stroke();
        }
      });
    }

    // === 绘制 3D 边界框在 2D 监控图像上的对齐投影线框 ===
    if (boxPos && boxSize && imageRef.current) {
      const img = imageRef.current;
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

      // 投影到 2D 归一化比例坐标
      const projBox = worldVertices.map(v => projectLidarToCamera(v, calibration));

      if (projBox.every(v => v.visible)) {
        // 转换成 Canvas 局部坐标
        const canvasPts = projBox.map(pt => ({
          x: pt.u * (img.naturalWidth * scale) + xOffset,
          y: pt.v * (img.naturalHeight * scale) + yOffset
        }));

        const drawEdge2D = (i, j, isDash = false) => {
          ctx.beginPath();
          ctx.moveTo(canvasPts[i].x, canvasPts[i].y);
          ctx.lineTo(canvasPts[j].x, canvasPts[j].y);
          if (isDash) {
            ctx.setLineDash([2 / zoom, 2 / zoom]);
          } else {
            ctx.setLineDash([]);
          }
          ctx.stroke();
        };

        // 绘制 3D 边界投影框 (底面三色线以表朝向，Neon Blue)
        ctx.strokeStyle = '#22d3ee'; // Neon Blue
        ctx.lineWidth = 1.5 / zoom;
        drawEdge2D(0, 1); drawEdge2D(1, 2); drawEdge2D(2, 3); drawEdge2D(3, 0);

        ctx.strokeStyle = '#a855f7'; // Neon Violet
        ctx.lineWidth = 1.5 / zoom;
        drawEdge2D(4, 5, true); drawEdge2D(5, 6, true); drawEdge2D(6, 7, true); drawEdge2D(7, 4, true);

        ctx.strokeStyle = 'rgba(255, 255, 255, 0.5)';
        ctx.lineWidth = 1 / zoom;
        drawEdge2D(0, 4); drawEdge2D(1, 5); drawEdge2D(2, 6); drawEdge2D(3, 7);
        ctx.setLineDash([]); // 还原虚线
      }
    }

    ctx.restore(); // 恢复变换，确保绝对 HUD 标语不被缩放变形

    // 绘制顶层绝对定位的自相交警告标语
    if (taskType === 'segmentation' && polygonPoints.length > 0) {
      const tempPts = [...polygonPoints, currentPos];
      const isCurrentSelfIntersecting = checkSelfIntersection(tempPts);
      if (isCurrentSelfIntersecting) {
        ctx.fillStyle = 'rgba(239, 68, 68, 0.9)';
        ctx.fillRect(10, 10, canvas.width - 20, 28);
        ctx.fillStyle = '#ffffff';
        ctx.font = 'bold 11px sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText('⚠️ 自相交警告：检测到几何连线自相交（非简单多边形），在此状态下无法闭合保存。请按 Ctrl+Z 撤销。', canvas.width / 2, 28);
        ctx.textAlign = 'start'; // 恢复对齐
      }
    }
  };

  useEffect(() => {
    const updateCanvasSize = () => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const parent = canvas.parentElement;
      if (parent) {
        const w = parent.clientWidth;
        const h = parent.clientHeight || 450;
        if (w > 0 && h > 0) {
          canvas.width = w;
          canvas.height = h;
          drawCanvas();
        }
      }
    };
    
    window.addEventListener('resize', updateCanvasSize);
    
    let timer = null;
    if (imgLoaded) {
      timer = setTimeout(updateCanvasSize, 100);
    }
    
    return () => {
      window.removeEventListener('resize', updateCanvasSize);
      if (timer) clearTimeout(timer);
    };
  }, [imgLoaded]);

  useEffect(() => {
    drawCanvas();
  }, [bboxes, imgLoaded, isDrawing, startPos, currentPos, polygonPoints, taskType, rippleAnimVal, zoom, panOffset, boxPos, boxSize, boxYaw]);

  // 物理阻尼惯性 Lerp 缓动动力学驱动器
  useEffect(() => {
    let animationFrameId;
    
    const tick = () => {
      // 1. 若非手动拖拽平移，应用摩擦阻尼惯性滑动
      if (!isPanningRef.current) {
        const vx = velocityRef.current.x;
        const vy = velocityRef.current.y;
        
        if (Math.abs(vx) > 0.05 || Math.abs(vy) > 0.05) {
          targetPanOffsetRef.current = {
            x: targetPanOffsetRef.current.x + vx,
            y: targetPanOffsetRef.current.y + vy
          };
          // 速度按摩擦因子衰减
          velocityRef.current = {
            x: vx * 0.88,
            y: vy * 0.88
          };
        } else {
          velocityRef.current = { x: 0, y: 0 };
        }
      }
      
      // 2. 利用线性插值 (Lerp) 平滑趋近目标视图状态
      const currentZoom = zoom;
      const currentPan = panOffset;
      const tZoom = targetZoomRef.current;
      const tPan = targetPanOffsetRef.current;
      
      const lerpFactor = 0.15; // 阻尼弹性因子
      
      const nextZoom = currentZoom + (tZoom - currentZoom) * lerpFactor;
      const nextPanX = currentPan.x + (tPan.x - currentPan.x) * lerpFactor;
      const nextPanY = currentPan.y + (tPan.y - currentPan.y) * lerpFactor;
      
      const zoomDiff = Math.abs(nextZoom - currentZoom);
      const panDiff = Math.max(Math.abs(nextPanX - currentPan.x), Math.abs(nextPanY - currentPan.y));
      
      // 当计算出的微小偏差足够大时，更新组件渲染状态，触发画板 redraw
      if (zoomDiff > 0.001 || panDiff > 0.05 || Math.abs(velocityRef.current.x) > 0.05) {
        setZoom(nextZoom);
        setPanOffset({ x: nextPanX, y: nextPanY });
      }
      
      animationFrameId = requestAnimationFrame(tick);
    };
    
    animationFrameId = requestAnimationFrame(tick);
    
    return () => {
      cancelAnimationFrame(animationFrameId);
    };
  }, [zoom, panOffset]);

  // 闭合多边形逻辑
  const handleClosePolygon = () => {
    if (polygonPoints.length < 3) {
      showToast("多边形至少需要 3 个顶点才能闭合！", "warning");
      return;
    }
    
    if (checkSelfIntersection(polygonPoints)) {
      showAlert("几何图形无效", "⚠️ 检测到多边形边缘线存在交叉重叠（自相交），这将导致导出的标签文件无法被标注框架识别。请撤销当前错误描点。");
      return;
    }
    
    const canvas = canvasRef.current;
    const img = imageRef.current;
    const scale = Math.min(canvas.width / img.naturalWidth, canvas.height / img.naturalHeight);
    const xOffset = (canvas.width - img.naturalWidth * scale) / 2;
    const yOffset = (canvas.height - img.naturalHeight * scale) / 2;
    
    // 相对坐标归一化
    const normalizedPoints = polygonPoints.map(p => {
      const nx = Math.max(0, Math.min(1.0, (p.x - xOffset) / (img.naturalWidth * scale)));
      const ny = Math.max(0, Math.min(1.0, (p.y - yOffset) / (img.naturalHeight * scale)));
      return [nx, ny];
    });
    
    const xs = normalizedPoints.map(p => p[0]);
    const ys = normalizedPoints.map(p => p[1]);
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);
    const box = [minY, minX, maxY, maxX];
    
    showPrompt("输入标注类别", "请输入多边形区域的目标标签 (例如: dog, face):", activeBoxLabel || "target", (labelInput) => {
      if (labelInput) {
        const cleanLabel = labelInput.trim();
        setActiveBoxLabel(cleanLabel);
        setBboxes([...bboxes, {
          label: cleanLabel,
          box: box,
          polygon: normalizedPoints,
          is_ai: false,
          confidence: 1.0
        }]);
        showToast(`成功添加多边形标签：${cleanLabel}`, "success");
      }
      setPolygonPoints([]);
    });
  };

  useEffect(() => {
    const handleKeyDown = (e) => {
      const isInputActive = document.activeElement && 
        (document.activeElement.tagName === 'INPUT' || document.activeElement.tagName === 'TEXTAREA');

      if ((e.ctrlKey || e.metaKey) && (e.key === 's' || e.key === 'S')) {
        e.preventDefault();
        handleSave();
      } else if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z')) {
        if (taskType === 'segmentation' && polygonPoints.length > 0) {
          e.preventDefault();
          setPolygonPoints(prev => prev.slice(0, -1));
          showToast("已撤销多边形上一个顶点", "info");
        } else if ((taskType === 'detection' || taskType === 'segmentation') && bboxes.length > 0) {
          e.preventDefault();
          const lastBbox = bboxes[bboxes.length - 1];
          setBboxes(prev => prev.slice(0, -1));
          showToast(`已撤销上一个保存的标注项：${lastBbox.label}`, "info");
        }
      } else if (!isInputActive && e.key === 'ArrowLeft') {
        e.preventDefault();
        handlePrevImage();
      } else if (!isInputActive && e.key === 'ArrowRight') {
        e.preventDefault();
        handleNextImage();
      } else if (taskType === 'segmentation') {
        if (polygonPoints.length >= 3 && (e.key === 'Enter' || e.key === 'Escape')) {
          e.preventDefault();
          handleClosePolygon();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [polygonPoints, bboxes, taskType, selectedImage, images]);

  // 鼠标滚轮缩放事件处理器 (支持以当前鼠标指针为轴的完美无缝缩放，集成阻尼缓动)
  const handleWheel = (e) => {
    if (taskType === 'classification') return;
    e.preventDefault();
    
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;
    
    const zoomFactor = 1.15;
    let newTargetZoom = targetZoomRef.current;
    if (e.deltaY < 0) {
      newTargetZoom = Math.min(newTargetZoom * zoomFactor, 10.0); // 最大放大 10 倍
    } else {
      newTargetZoom = Math.max(newTargetZoom / zoomFactor, 0.5);  // 最小缩小 0.5 倍
    }
    
    if (newTargetZoom === targetZoomRef.current) return;
    
    const cx = canvas.width / 2;
    const cy = canvas.height / 2;
    
    const oldZoom = targetZoomRef.current;
    const oldPanX = targetPanOffsetRef.current.x;
    const oldPanY = targetPanOffsetRef.current.y;
    
    // 滚轮缩放坐标补偿平移偏置算法，保证缩放前后鼠标指针钉在同一个图像空间像素点上
    const newPanX = mouseX - cx - (mouseX - cx - oldPanX) * (newTargetZoom / oldZoom);
    const newPanY = mouseY - cy - (mouseY - cy - oldPanY) * (newTargetZoom / oldZoom);
    
    targetZoomRef.current = newTargetZoom;
    targetPanOffsetRef.current = { x: newPanX, y: newPanY };
  };

  // 一键重置视图
  const resetView = () => {
    targetZoomRef.current = 1.0;
    targetPanOffsetRef.current = { x: 0, y: 0 };
    velocityRef.current = { x: 0, y: 0 };
    setIsPanning(false);
    isPanningRef.current = false;
    showToast("画布缩放与平移视图已成功还原", "info");
  };

  const handleMouseDown = (e) => {
    if (taskType === 'classification') return;
    
    // === 3D 联合标定对齐反投影联动 (Alt + 鼠标左键点击) ===
    if (e.button === 0 && e.altKey) {
      const img = imageRef.current;
      if (!img) return;
      const canvas = canvasRef.current;
      const rect = canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      
      const { x: tx, y: ty } = getUntransformedPos(x, y);
      
      const scale = Math.min(canvas.width / img.naturalWidth, canvas.height / img.naturalHeight);
      const xOffset = (canvas.width - img.naturalWidth * scale) / 2;
      const yOffset = (canvas.height - img.naturalHeight * scale) / 2;
      
      const nx = (tx - xOffset) / (img.naturalWidth * scale);
      const ny = (ty - yOffset) / (img.naturalHeight * scale);
      
      const lidarPos = projectCameraToLidar(nx, ny, calibration);
      setBoxPos(p => ({
        ...p,
        x: lidarPos.x,
        y: lidarPos.y
      }));
      showToast(`已反投影更新 3D BBox 中心到雷达平面: X=${lidarPos.x.toFixed(2)}m, Y=${lidarPos.y.toFixed(2)}m`, "success");
      return;
    }
    
    // 如果处于只读模式且用户尝试左键画框，进行拦截
    if (isReadOnly && e.button !== 2) {
      showToast("⚠️ 当前为只读预览模式，无法执行绘制。图片目前正被其他协作用户锁定。", "warning");
      return;
    }
    
    const canvas = canvasRef.current;
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    
    // 鼠标右键按下：进入画布平移拖拽模式 (button === 2)
    if (e.button === 2) {
      setIsPanning(true);
      isPanningRef.current = true;
      setLastPanPos({ x, y });
      velocityRef.current = { x: 0, y: 0 };
      return;
    }
    
    // 鼠标左键按下：执行描点/框选交互，对物理点击点执行反向逆坐标矩阵变换
    const { x: tx, y: ty } = getUntransformedPos(x, y);
    
    if (taskType === 'segmentation' && isSemiAuto) {
      if (semiAutoMode === 'bbox') {
        setIsDrawing(true);
        setStartPos({ x: tx, y: ty });
        setCurrentPos({ x: tx, y: ty });
      } else if (semiAutoMode === 'clicks') {
        const img = imageRef.current;
        const scale = Math.min(canvas.width / img.naturalWidth, canvas.height / img.naturalHeight);
        const xOffset = (canvas.width - img.naturalWidth * scale) / 2;
        const yOffset = (canvas.height - img.naturalHeight * scale) / 2;
        
        // 转化为相对图像的归一化坐标
        const nx = (tx - xOffset) / (img.naturalWidth * scale);
        const ny = (ty - yOffset) / (img.naturalHeight * scale);
        
        // 判定前景/背景：左键点击为前景，按 Shift 或 Ctrl 点击为背景
        const isForeground = !e.shiftKey && !e.ctrlKey;
        const newClick = { x: nx, y: ny, is_foreground: isForeground };
        const updatedClicks = [...semiAutoClicks, newClick];
        setSemiAutoClicks(updatedClicks);
        
        // 触发 GrabCut 分割
        runGrabCutInteraction(null, updatedClicks);
      }
      return;
    }
    
    if (taskType === 'detection') {
      setIsDrawing(true);
      setStartPos({ x: tx, y: ty });
      setCurrentPos({ x: tx, y: ty });
    } else if (taskType === 'segmentation') {
      if (e.detail === 2) {
        handleClosePolygon();
        return;
      }
      setPolygonPoints(prev => [...prev, { x: tx, y: ty }]);
      setCurrentPos({ x: tx, y: ty });
    }
  };

  const handleMouseMove = (e) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    
    // 赛博十字线依然紧跟物理鼠标，保留绝对物理相对坐标
    setHoverPos({ x, y });
    
    // 如果处于画布平移拖拽状态，动态计算偏移量
    if (isPanning) {
      const dx = x - lastPanPos.x;
      const dy = y - lastPanPos.y;
      targetPanOffsetRef.current = {
        x: targetPanOffsetRef.current.x + dx,
        y: targetPanOffsetRef.current.y + dy
      };
      velocityRef.current = { x: dx, y: dy };
      setLastPanPos({ x, y });
      return;
    }
    
    // 绘图交互应用逆坐标变换，使其钉在图片原像素坐标上
    const { x: tx, y: ty } = getUntransformedPos(x, y);
    
    let finalTx = tx;
    let finalTy = ty;
    
    // 磁力吸附与共享边吸附：手工分割标注模式下生效
    if (taskType === 'segmentation' && !isSemiAuto) {
      const img = imageRef.current;
      const snapRadius = 8 / zoom; // 自适应吸附半径
      let foundSnap = false;
      
      // 1. 优先吸附到当前正在绘制的多边形的已有顶点上
      if (polygonPoints.length > 0) {
        for (const pt of polygonPoints) {
          const dist = Math.hypot(pt.x - tx, pt.y - ty);
          if (dist < snapRadius) {
            finalTx = pt.x;
            finalTy = pt.y;
            foundSnap = true;
            break;
          }
        }
      }
      
      // 2. 其次吸附到其他已存多边形实例的所有顶点上 (顶点级拓扑吸附)
      if (!foundSnap && img && bboxes.length > 0) {
        const W = img.naturalWidth;
        const H = img.naturalHeight;
        for (const b of bboxes) {
          if (b.polygon && b.polygon.length > 0) {
            for (const pt of b.polygon) {
              const px = pt[0] * W;
              const py = pt[1] * H;
              const dist = Math.hypot(px - tx, py - ty);
              if (dist < snapRadius) {
                finalTx = px;
                finalTy = py;
                foundSnap = true;
                break;
              }
            }
          }
          if (foundSnap) break;
        }
      }
      
      // 3. 最后吸附到其他已存多边形实例的所有相邻边线上 (线段级共享边吸附)
      if (!foundSnap && img && bboxes.length > 0) {
        const W = img.naturalWidth;
        const H = img.naturalHeight;
        let minSegmentDist = snapRadius;
        let snapX = tx;
        let snapY = ty;
        
        for (const b of bboxes) {
          if (b.polygon && b.polygon.length > 1) {
            const len = b.polygon.length;
            for (let i = 0; i < len; i++) {
              const p1 = b.polygon[i];
              const p2 = b.polygon[(i + 1) % len];
              const x1 = p1[0] * W;
              const y1 = p1[1] * H;
              const x2 = p2[0] * W;
              const y2 = p2[1] * H;
              
              const dx = x2 - x1;
              const dy = y2 - y1;
              const l2 = dx * dx + dy * dy;
              if (l2 === 0) continue;
              
              let t = ((tx - x1) * dx + (ty - y1) * dy) / l2;
              t = Math.max(0, Math.min(1, t)); // 限制在线段区间内
              
              const projX = x1 + t * dx;
              const projY = y1 + t * dy;
              
              const dist = Math.hypot(projX - tx, projY - ty);
              if (dist < minSegmentDist) {
                minSegmentDist = dist;
                snapX = projX;
                snapY = projY;
                foundSnap = true;
              }
            }
          }
        }
        if (foundSnap) {
          finalTx = snapX;
          finalTy = snapY;
        }
      }
    }
    
    if (taskType === 'detection' && isDrawing) {
      setCurrentPos({ x: finalTx, y: finalTy });
    } else if (taskType === 'segmentation' && (polygonPoints.length > 0 || isDrawing)) {
      setCurrentPos({ x: finalTx, y: finalTy });
    }
  };

  const handleMouseUp = (e) => {
    // 鼠标右键弹起，结束平移拖拽
    if (e.button === 2) {
      setIsPanning(false);
      isPanningRef.current = false;
      return;
    }
    
    const canvas = canvasRef.current;
    const img = imageRef.current;
    
    // 交互式 GrabCut BBox 模式
    if (taskType === 'segmentation' && isSemiAuto && semiAutoMode === 'bbox' && isDrawing) {
      setIsDrawing(false);
      const rect = canvas.getBoundingClientRect();
      const { x: tx, y: ty } = getUntransformedPos(e.clientX - rect.left, e.clientY - rect.top);
      
      const scale = Math.min(canvas.width / img.naturalWidth, canvas.height / img.naturalHeight);
      const xOffset = (canvas.width - img.naturalWidth * scale) / 2;
      const yOffset = (canvas.height - img.naturalHeight * scale) / 2;
      
      const x1 = Math.min(startPos.x, tx);
      const y1 = Math.min(startPos.y, ty);
      const x2 = Math.max(startPos.x, tx);
      const y2 = Math.max(startPos.y, ty);
      
      if (x2 - x1 < 8 || y2 - y1 < 8) return;
      
      const ymin = Math.max(0, (y1 - yOffset) / (img.naturalHeight * scale));
      const xmin = Math.max(0, (x1 - xOffset) / (img.naturalWidth * scale));
      const ymax = Math.min(1.0, (y2 - yOffset) / (img.naturalHeight * scale));
      const xmax = Math.min(1.0, (x2 - xOffset) / (img.naturalWidth * scale));
      
      runGrabCutInteraction([ymin, xmin, ymax, xmax], null);
      return;
    }
    
    if (taskType !== 'detection' || !isDrawing) return;
    setIsDrawing(false);
    
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    
    // 应用逆坐标变换获取终点坐标
    const { x: tx, y: ty } = getUntransformedPos(x, y);
    
    const scale = Math.min(canvas.width / img.naturalWidth, canvas.height / img.naturalHeight);
    const xOffset = (canvas.width - img.naturalWidth * scale) / 2;
    const yOffset = (canvas.height - img.naturalHeight * scale) / 2;
    
    const x1 = Math.min(startPos.x, tx);
    const y1 = Math.min(startPos.y, ty);
    const x2 = Math.max(startPos.x, tx);
    const y2 = Math.max(startPos.y, ty);
    
    if (x2 - x1 < 8 || y2 - y1 < 8) return;
    
    const ymin = Math.max(0, (y1 - yOffset) / (img.naturalHeight * scale));
    const xmin = Math.max(0, (x1 - xOffset) / (img.naturalWidth * scale));
    const ymax = Math.min(1.0, (y2 - yOffset) / (img.naturalHeight * scale));
    const xmax = Math.min(1.0, (x2 - xOffset) / (img.naturalWidth * scale));
    
    showPrompt("输入标注类别", "请输入该框的标注标签名称 (例如: car, person):", activeBoxLabel || "target", (labelInput) => {
      if (labelInput) {
        const cleanLabel = labelInput.trim();
        setActiveBoxLabel(cleanLabel);
        setBboxes([...bboxes, {
          label: cleanLabel,
          box: [ymin, xmin, ymax, xmax],
          polygon: null,
          is_ai: false,
          confidence: 1.0
        }]);
        showToast(`成功添加检测框标签：${cleanLabel}`, "success");
      }
    });
  };

  // AI 辅助预标注
  const handleAIPredict = async () => {
    if (!selectedImage) return;
    setAiLoading(true);
    showToast("云端/本地大模型 AI 推理进行中，请稍候...", "info");
    
    const extra = {};
    if (modelSource === 'api') extra.api_provider = apiProvider;
    if (modelSource === 'onnx') extra.model_path = modelPath;
    if (modelSource === 'pytorch') {
      extra.model_path = modelPath;
      extra.backbone = backbone;
    }
    
    try {
      const res = await apiService.predictPrelabel(selectedImage.id, modelSource, taskType, extra);
      
      if (taskType === 'classification') {
        setClassLabel(res.result.label);
        showToast(`AI 分类推荐标签为：${res.result.label}`, "success");
      } else {
        setBboxes(res.results.map(item => ({
          label: item.label,
          box: item.box,
          is_ai: true,
          confidence: item.confidence !== undefined ? item.confidence : 1.0
        })));
        showToast(`AI 辅助推理成功！已绘制 ${res.results.length} 个备选矩形框`, "success");
      }
    } catch (err) {
      showToast(`AI预标注出错: ${err.message}`, "error");
    } finally {
      setAiLoading(false);
    }
  };

  const handleClearLowConfAI = () => {
    const updated = bboxes.filter(b => !b.is_ai || b.confidence >= minConfidence);
    setBboxes(updated);
    showToast(`已批量丢弃置信度低于 ${minConfidence.toFixed(2)} 的 AI 预标注`, "info");
  };

  const handleAcceptAllAI = () => {
    const updated = bboxes.map(b => b.is_ai ? { ...b, is_ai: false } : b);
    setBboxes(updated);
    showToast("已成功将所有 AI 预标注转换为确认的人工标注", "success");
  };

  // 保存标注结果
  const handleSave = async () => {
    if (!selectedImage) return;
    
    if (isReadOnly) {
      showToast("⚠️ 当前处于只读模式，无法保存修改。图片正被其他用户编辑占用。", "error");
      return;
    }
    
    const annotations = taskType === 'classification' 
      ? [{ label: classLabel, is_ai: false, confidence: 1.0 }] 
      : bboxes.map(b => ({ 
          label: b.label, 
          box: b.box, 
          polygon: b.polygon || null,
          is_ai: b.is_ai,
          confidence: b.confidence !== undefined ? b.confidence : 1.0
        }));
      
    try {
      await apiService.saveAnnotations(selectedImage.id, taskType, annotations, username);
      showToast("当前图像的标注数据已持久化录入数据库", "success");
      if (onLabelSaved) onLabelSaved();
    } catch (err) {
      showToast(`保存失败: ${err.message}`, "error");
    }
  };

  const handleExport = async (format) => {
    try {
      showToast(`正在后台为您拉起 ${format.toUpperCase()} 格式的数据集打包任务...`, "info");
      const response = await fetch(`/api/export-dataset?format=${format}`);
      if (!response.ok) {
        throw new Error(`HTTP 异常! 状态码: ${response.status}`);
      }
      const data = await response.json();
      if (data.status !== "success" || !data.task_id) {
        throw new Error(data.message || "无法拉起导出任务");
      }
      
      const taskId = data.task_id;
      
      // 启动定时轮询，不断检测导出任务的进度与状态
      const pollInterval = setInterval(async () => {
        try {
          const statusRes = await fetch(`/api/export-dataset/status?task_id=${taskId}`);
          if (!statusRes.ok) {
            clearInterval(pollInterval);
            showToast(`获取打包状态失败`, "error");
            return;
          }
          const statusData = await statusRes.json();
          if (statusData.status === "completed") {
            clearInterval(pollInterval);
            showToast("🎉 数据集打包完成，已开始下载 ZIP！", "success");
            window.location.href = `/api/export-dataset/download?task_id=${taskId}`;
          } else if (statusData.status === "failed") {
            clearInterval(pollInterval);
            showToast(`打包任务执行失败: ${statusData.message}`, "error");
          } else {
            // 持续向用户反馈后台打包进度细节
            showToast(`📦 数据集压缩打包中 (${statusData.progress}%): ${statusData.message}`, "info");
          }
        } catch (pollErr) {
          clearInterval(pollInterval);
          showToast(`轮询打包进度遇到异常: ${pollErr.message}`, "error");
        }
      }, 1500);
      
    } catch (err) {
      showToast(`导出失败: ${err.message}`, "error");
    }
  };

  const handlePrevImage = () => {
    if (!selectedImage || images.length === 0 || !onNavigateImage) return;
    const currentIndex = images.findIndex(img => img.id === selectedImage.id);
    if (currentIndex > 0) {
      onNavigateImage(images[currentIndex - 1]);
    }
  };

  const handleNextImage = () => {
    if (!selectedImage || images.length === 0 || !onNavigateImage) return;
    const currentIndex = images.findIndex(img => img.id === selectedImage.id);
    if (currentIndex < images.length - 1) {
      onNavigateImage(images[currentIndex + 1]);
    }
  };

  return (
    <div className="labeler-container">
      
      {/* 左侧控制：AI 预标注配置 */}
      <div className="double-bezel-outer">
        <div className="double-bezel-inner sidebar-panel">
          <div className="labeler-title-row">
            <h3 className="labeler-title">AI 辅助预标注</h3>
            <button 
              type="button" 
              onClick={() => { setShowConfigModal(true); loadApiSettings(); }}
              className="btn-secondary labeler-setup-key-btn"
            >
              ⚙️ 设置密钥
            </button>
          </div>
          
          <div className="flex-column gap-10">
            <label className="labeler-label-text">模型导入源</label>
            <select value={modelSource} onChange={(e) => setModelSource(e.target.value)} className="input-field labeler-select-field">
              <option value="api">市面多模态大模型 API</option>
              <option value="onnx">本地 ONNX 权重文件</option>
              <option value="pytorch">本地 PyTorch 权重文件 (.pth)</option>
            </select>
          </div>

          {modelSource === 'api' && (
            <div className="flex-column gap-10">
              <label className="labeler-label-text">大模型提供商</label>
              <select value={apiProvider} onChange={(e) => setApiProvider(e.target.value)} className="input-field labeler-select-field">
                <option value="openai">OpenAI (gpt-4o)</option>
                <option value="claude">Anthropic (claude-3-5-sonnet)</option>
                <option value="domestic">国内 DeepSeek 视觉模型</option>
              </select>
            </div>
          )}

          {(modelSource === 'onnx' || modelSource === 'pytorch') && (
            <div className="flex-column gap-10">
              <label className="labeler-label-text">选择本地权重</label>
              <select 
                className="input-field labeler-select-field" 
                value={modelPath} 
                onChange={(e) => setModelPath(e.target.value)}
              >
                {modelsList
                  .filter(m => modelSource === 'onnx' ? m.filename.endsWith('.onnx') : (m.filename.endsWith('.pth') || m.filename.endsWith('.pt')))
                  .map((m, idx) => (
                    <option key={idx} value={m.local_path}>{m.filename} ({m.size_mb} MB)</option>
                  ))
                }
                {modelsList.filter(m => modelSource === 'onnx' ? m.filename.endsWith('.onnx') : (m.filename.endsWith('.pth') || m.filename.endsWith('.pt'))).length === 0 && (
                  <option value="">暂无适用权重，请先上传</option>
                )}
              </select>
            </div>
          )}

          {modelSource === 'pytorch' && (
            <div className="flex-column gap-10">
              <label className="labeler-label-text">网络结构骨架</label>
              <select value={backbone} onChange={(e) => setBackbone(e.target.value)} className="input-field labeler-select-field">
                <option value="resnet50">ResNet-50</option>
                <option value="resnet18">ResNet-18</option>
                <option value="mobilenet_v3">MobileNet V3</option>
              </select>
            </div>
          )}

          <button 
            type="button"
            onClick={handleAIPredict} 
            className="btn-premium-action" 
            style={{ width: '100%', justifyContent: 'center' }}
            disabled={aiLoading || !selectedImage}
          >
            <span>{aiLoading ? 'AI 计算中...' : '💡 一键 AI 预标注'}</span>
            <span className="btn-icon-circle">
              {aiLoading ? (
                <span className="spinner-container"></span>
              ) : (
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="9 18 15 12 9 6"/>
                </svg>
              )}
            </span>
          </button>

          <hr className="labeler-hr" />
          
          <h3 className="labeler-subtitle">任务类别设置</h3>
          <div className="tab-select-container">
            <button 
              type="button"
              onClick={() => { setTaskType('classification'); setPolygonPoints([]); }}
              className={`tab-select-btn ${taskType === 'classification' ? 'active' : ''} labeler-sub-tab-btn`}
            >
              分类
            </button>
            <button 
              type="button"
              onClick={() => { setTaskType('detection'); setPolygonPoints([]); }}
              className={`tab-select-btn ${taskType === 'detection' ? 'active' : ''} labeler-sub-tab-btn`}
            >
              检测
            </button>
            <button 
              type="button"
              onClick={() => { setTaskType('segmentation'); setPolygonPoints([]); }}
              className={`tab-select-btn ${taskType === 'segmentation' ? 'active' : ''} labeler-sub-tab-btn`}
            >
              分割
            </button>
            <button 
              type="button"
              onClick={() => { setTaskType('3d_lidar'); setPolygonPoints([]); }}
              className={`tab-select-btn ${taskType === '3d_lidar' ? 'active' : ''} labeler-sub-tab-btn`}
            >
              3D LIDAR
            </button>
          </div>

          {taskType === 'classification' && (
            <div className="labeler-input-group">
              <label className="labeler-label-text">输入分类标签</label>
              <input 
                type="text" 
                className="input-field labeler-input-field" 
                value={classLabel} 
                placeholder="例如: cat"
                onChange={(e) => setClassLabel(e.target.value)}
                disabled={isReadOnly}
              />
            </div>
          )}
          
          {taskType === 'detection' && (
            <div className="labeler-instruction-text">
              🖱️ 矩形框标定：在右侧图像上拖拽鼠标以绘制检测框。
            </div>
          )}

          {taskType === 'segmentation' && (
            <div className="flex-column gap-10 labeler-instruction-text">
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '6px 0', borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
                <span style={{ fontSize: '11px', fontWeight: 'bold', color: 'var(--accent-color)' }}>半自动辅助标注 (GrabCut)</span>
                <input 
                  type="checkbox" 
                  checked={isSemiAuto} 
                  onChange={(e) => {
                    setIsSemiAuto(e.target.checked);
                    setPolygonPoints([]);
                    setSemiAutoClicks([]);
                  }} 
                  style={{ cursor: 'pointer' }}
                />
              </div>
              
              {isSemiAuto ? (
                <div className="flex-column gap-8" style={{ background: 'rgba(255,255,255,0.02)', padding: '8px', borderRadius: '4px', border: '1px solid rgba(16, 185, 129, 0.15)' }}>
                  <div style={{ display: 'flex', gap: '6px' }}>
                    <button
                      type="button"
                      onClick={() => { setSemiAutoMode('bbox'); setPolygonPoints([]); setSemiAutoClicks([]); }}
                      className={`tab-select-btn ${semiAutoMode === 'bbox' ? 'active' : ''}`}
                      style={{ flex: 1, padding: '3px', fontSize: '10px', height: '22px' }}
                    >
                      BBox 框选
                    </button>
                    <button
                      type="button"
                      onClick={() => { setSemiAutoMode('clicks'); setPolygonPoints([]); setSemiAutoClicks([]); }}
                      className={`tab-select-btn ${semiAutoMode === 'clicks' ? 'active' : ''}`}
                      style={{ flex: 1, padding: '3px', fontSize: '10px', height: '22px' }}
                    >
                      魔棒点击
                    </button>
                  </div>
                  <span style={{ fontSize: '10px', color: '#94a3b8', lineHeight: '1.4', display: 'block' }}>
                    {semiAutoMode === 'bbox' 
                      ? '🖱️ 框选：鼠标在右侧图像上拉框包裹目标物体，后端自动提取轮廓。'
                      : '🖱️ 魔棒：左键点击物体内部添加绿色前景点，Ctrl/Shift+左键添加红色背景点。'}
                  </span>
                  {semiAutoClicks.length > 0 && (
                    <button
                      type="button"
                      onClick={() => { setSemiAutoClicks([]); setPolygonPoints([]); }}
                      className="btn-secondary"
                      style={{ width: '100%', fontSize: '10px', padding: '2px 0', height: '20px' }}
                    >
                      重置点击种子点
                    </button>
                  )}
                </div>
              ) : (
                <span>🖱️ 多边形勾勒：在右侧连续左击连线，按 <b>Enter</b> 闭合，支持 Ctrl+Z 撤销。</span>
              )}
              
              {polygonPoints.length > 0 && (
                <div className="labeler-seg-action-row">
                  <button 
                    type="button"
                    onClick={() => {
                      setPolygonPoints(prev => prev.slice(0, -1));
                      if (isSemiAuto && semiAutoClicks.length > 0) {
                        setSemiAutoClicks(prev => prev.slice(0, -1));
                      }
                    }}
                    className="btn-secondary labeler-seg-action-btn"
                  >
                    撤销顶点
                  </button>
                  <button 
                    type="button"
                    onClick={() => {
                      setPolygonPoints([]);
                      setSemiAutoClicks([]);
                    }}
                    className="btn-secondary labeler-seg-clear-btn"
                  >
                    全部清除
                  </button>
                </div>
              )}
            </div>
          )}
          {taskType === '3d_lidar' && (
            <div className="labeler-instruction-text" style={{ marginTop: '15px' }}>
              <span>🛸 3D Lidar 雷达空间标注模块已预留开启。</span>
              <p style={{ marginTop: '8px', lineHeight: '1.4' }}>
                当前为 LiDAR 激光雷达点云 3D 标定视口。支持对立体 3D Bounding Box 的中心位置、高宽深尺寸以及偏航航向角 (Yaw) 进行多维度的精密交互微调。
              </p>
            </div>
          )}
        </div>
      </div>

      {/* 中间 Canvas 标注视口 (已抽取高聚合子组件) */}
      {/* 中间 Canvas 标注视口 (已抽取高聚合子组件) */}
      {taskType === '3d_lidar' ? (
        <div className="flex-row gap-20" style={{ flex: 1, minHeight: '500px', width: '100%' }}>
          {/* 左侧：2D 监控图片视口，用于辅助标定，并在其上绘制 3D 投影框 */}
          <div style={{
            flex: 1,
            display: 'flex',
            flexDirection: 'column',
            backgroundColor: '#0b0f17',
            padding: '15px',
            borderRadius: '12px',
            border: '1px solid rgba(255, 255, 255, 0.08)'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
              <span style={{ fontSize: '13px', color: '#f3f4f6' }}>📸 2D 监控相机投影视口 (Camera Proj) - Alt+左键点击可重定位 3D BBox</span>
              <button
                type="button"
                className="btn-premium-action"
                style={{ padding: '3px 10px', fontSize: '11px', height: '24px' }}
                onClick={() => setShowCalibPanel(p => !p)}
              >
                <span>{showCalibPanel ? '隐藏标定面板' : '🛠️ 标定微调面板'}</span>
              </button>
            </div>

            {showCalibPanel && (
              <div className="glass-panel" style={{ padding: '12px', marginBottom: '12px', border: '1px dashed rgba(34, 211, 238, 0.4)', borderRadius: '8px', background: 'rgba(6, 8, 13, 0.6)', backdropFilter: 'blur(8px)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
                  <span style={{ fontSize: '11px', color: '#22d3ee', fontWeight: 'bold' }}>📐 标定外参/内参目视半自动微调 (HUD Extrinsic/Intrinsic Calibration)</span>
                  <button
                    type="button"
                    className="btn-premium-action"
                    style={{ padding: '2px 8px', fontSize: '10px', height: '20px', background: 'rgba(34, 211, 238, 0.15)', borderColor: 'rgba(34, 211, 238, 0.4)' }}
                    onClick={handleSaveCalibration}
                  >
                    <span>保存标定矩阵</span>
                  </button>
                </div>
                
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '10px', fontSize: '10px' }}>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
                      <span>外参平移 Tx (左/右):</span>
                      <span style={{ color: '#22d3ee', fontWeight: 'bold' }}>{calibration.T.x.toFixed(2)}m</span>
                    </div>
                    <input
                      type="range"
                      min="-2.0"
                      max="2.0"
                      step="0.05"
                      value={calibration.T.x}
                      onChange={(e) => setCalibration(p => ({ ...p, T: { ...p.T, x: parseFloat(e.target.value) } }))}
                      style={{ width: '100%', accentColor: '#22d3ee' }}
                    />
                    
                    <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
                      <span>外参平移 Ty (下/上):</span>
                      <span style={{ color: '#22d3ee', fontWeight: 'bold' }}>{calibration.T.y.toFixed(2)}m</span>
                    </div>
                    <input
                      type="range"
                      min="-2.0"
                      max="2.0"
                      step="0.05"
                      value={calibration.T.y}
                      onChange={(e) => setCalibration(p => ({ ...p, T: { ...p.T, y: parseFloat(e.target.value) } }))}
                      style={{ width: '100%', accentColor: '#22d3ee' }}
                    />

                    <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
                      <span>外参平移 Tz (后/前):</span>
                      <span style={{ color: '#22d3ee', fontWeight: 'bold' }}>{calibration.T.z.toFixed(2)}m</span>
                    </div>
                    <input
                      type="range"
                      min="-3.0"
                      max="0.0"
                      step="0.05"
                      value={calibration.T.z}
                      onChange={(e) => setCalibration(p => ({ ...p, T: { ...p.T, z: parseFloat(e.target.value) } }))}
                      style={{ width: '100%', accentColor: '#22d3ee' }}
                    />
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
                      <span>外参俯仰 Pitch (倾角):</span>
                      <span style={{ color: '#a855f7', fontWeight: 'bold' }}>{calibration.pitch.toFixed(1)}°</span>
                    </div>
                    <input
                      type="range"
                      min="-30.0"
                      max="45.0"
                      step="0.5"
                      value={calibration.pitch}
                      onChange={(e) => setCalibration(p => ({ ...p, pitch: parseFloat(e.target.value) }))}
                      style={{ width: '100%', accentColor: '#a855f7' }}
                    />
                    
                    <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
                      <span>地面基准高度 Z:</span>
                      <span style={{ color: '#a855f7', fontWeight: 'bold' }}>{calibration.groundZ.toFixed(2)}m</span>
                    </div>
                    <input
                      type="range"
                      min="-3.0"
                      max="-0.5"
                      step="0.05"
                      value={calibration.groundZ}
                      onChange={(e) => setCalibration(p => ({ ...p, groundZ: parseFloat(e.target.value) }))}
                      style={{ width: '100%', accentColor: '#a855f7' }}
                    />
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
                      <span>内参焦距 fx / fy (Focal):</span>
                      <span style={{ color: '#eab308', fontWeight: 'bold' }}>{calibration.K.fx.toFixed(0)} px</span>
                    </div>
                    <input
                      type="range"
                      min="200"
                      max="1000"
                      step="5"
                      value={calibration.K.fx}
                      onChange={(e) => {
                        const val = parseFloat(e.target.value);
                        setCalibration(p => ({ ...p, K: { ...p.K, fx: val, fy: val } }));
                      }}
                      style={{ width: '100%', accentColor: '#eab308' }}
                    />
                    
                    <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
                      <span>内参中心 cx (水平):</span>
                      <span style={{ color: '#eab308', fontWeight: 'bold' }}>{calibration.K.cx.toFixed(0)} px</span>
                    </div>
                    <input
                      type="range"
                      min="200"
                      max="450"
                      step="2"
                      value={calibration.K.cx}
                      onChange={(e) => setCalibration(p => ({ ...p, K: { ...p.K, cx: parseFloat(e.target.value) } }))}
                      style={{ width: '100%', accentColor: '#eab308' }}
                    />

                    <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
                      <span>内参中心 cy (垂直):</span>
                      <span style={{ color: '#eab308', fontWeight: 'bold' }}>{calibration.K.cy.toFixed(0)} px</span>
                    </div>
                    <input
                      type="range"
                      min="150"
                      max="330"
                      step="2"
                      value={calibration.K.cy}
                      onChange={(e) => setCalibration(p => ({ ...p, K: { ...p.K, cy: parseFloat(e.target.value) } }))}
                      style={{ width: '100%', accentColor: '#eab308' }}
                    />
                  </div>
                </div>
              </div>
            )}

            <LabelerCanvas 
              selectedImage={selectedImage}
              images={images}
              taskType={taskType}
              imgLoaded={imgLoaded}
              setImgLoaded={setImgLoaded}
              canvasRef={canvasRef}
              imageRef={imageRef}
              hoverPos={hoverPos}
              setHoverPos={setHoverPos}
              handleMouseDown={handleMouseDown}
              handleMouseMove={handleMouseMove}
              handleMouseUp={handleMouseUp}
              handlePrevImage={handlePrevImage}
              handleNextImage={handleNextImage}
              handleSave={handleSave}
              zoom={zoom}
              panOffset={panOffset}
              handleWheel={handleWheel}
              resetView={resetView}
              isReadOnly={isReadOnly}
            />
          </div>

          {/* 右侧：3D 激光点云交互视口 */}
          <div style={{
            flex: 1.2,
            display: 'flex',
            flexDirection: 'column',
            backgroundColor: '#0b0f17',
            padding: '15px',
            borderRadius: '12px',
            border: '1px solid rgba(255, 255, 255, 0.08)'
          }}>
            <LidarPoint3DViewer 
              showToast={showToast} 
              boxPos={boxPos}
              setBoxPos={setBoxPos}
              boxSize={boxSize}
              setBoxSize={setBoxSize}
              boxYaw={boxYaw}
              setBoxYaw={setBoxYaw}
              imageId={selectedImage?.id}
              calibration={calibration}
              setCalibration={setCalibration}
            />
          </div>
        </div>
      ) : (
        <LabelerCanvas 
          selectedImage={selectedImage}
          images={images}
          taskType={taskType}
          imgLoaded={imgLoaded}
          setImgLoaded={setImgLoaded}
          canvasRef={canvasRef}
          imageRef={imageRef}
          hoverPos={hoverPos}
          setHoverPos={setHoverPos}
          handleMouseDown={handleMouseDown}
          handleMouseMove={handleMouseMove}
          handleMouseUp={handleMouseUp}
          handlePrevImage={handlePrevImage}
          handleNextImage={handleNextImage}
          handleSave={handleSave}
          zoom={zoom}
          panOffset={panOffset}
          handleWheel={handleWheel}
          resetView={resetView}
          isReadOnly={isReadOnly}
        />
      )}

      {/* 右侧面板：已存标注与导出 (已抽取高聚合子组件) */}
      <AssetSidebar 
        selectedImage={selectedImage}
        taskType={taskType}
        classLabel={classLabel}
        bboxes={bboxes}
        setBboxes={setBboxes}
        showToast={showToast}
        handleExport={handleExport}
        minConfidence={minConfidence}
        setMinConfidence={setMinConfidence}
        onClearLowConfAI={handleClearLowConfAI}
        onAcceptAllAI={handleAcceptAllAI}
      />

      {/* Cloud API settings modal (已抽取高聚合子组件) */}
      <ApiConfigModal 
        showConfigModal={showConfigModal}
        setShowConfigModal={setShowConfigModal}
        apiConfig={apiConfig}
        setApiConfig={setApiConfig}
        saveConfigLoading={saveConfigLoading}
        handleSaveApiSettings={handleSaveApiSettings}
      />

      {/* 快捷键全局 HUD 指示大盘 (抽屉折叠展开样式) */}
      <div 
        className={`keyboard-hud-panel ${showKeyboardHelp ? 'expanded' : 'collapsed'}`}
        style={{
          position: 'fixed',
          bottom: '20px',
          left: '20px',
          zIndex: 1000,
          transition: 'all 0.3s cubic-bezier(0.4, 0, 0.2, 1)',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'flex-start'
        }}
      >
        {!showKeyboardHelp ? (
          <button
            onClick={() => setShowKeyboardHelp(true)}
            className="btn-secondary"
            style={{
              width: '40px',
              height: '40px',
              borderRadius: '50%',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: '18px',
              background: '#090d16',
              border: '1.5px solid var(--accent-color)',
              boxShadow: '0 0 10px rgba(16, 185, 129, 0.4), inset 0 1px 0 rgba(255,255,255,0.05)',
              cursor: 'pointer'
            }}
            title="查看快捷键面板"
          >
            ⌨️
          </button>
        ) : (
          <div style={{
            background: 'rgba(5, 7, 12, 0.95)',
            border: '1.5px solid var(--accent-color)',
            boxShadow: '0 8px 32px 0 rgba(0, 0, 0, 0.5), 0 0 15px rgba(16, 185, 129, 0.2)',
            borderRadius: '10px',
            padding: '12px 16px',
            backdropFilter: 'blur(8px)'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px', borderBottom: '1px solid rgba(255,255,255,0.08)', paddingBottom: '6px' }}>
              <span style={{ fontWeight: 'bold', color: 'var(--accent-color)', fontSize: '12px' }}>⌨️ 快捷键面板</span>
              <button 
                onClick={() => setShowKeyboardHelp(false)}
                style={{
                  background: 'none',
                  border: 'none',
                  color: '#94a3b8',
                  cursor: 'pointer',
                  fontSize: '14px',
                  padding: '0 4px'
                }}
              >
                ✕
              </button>
            </div>
            <div className="keyboard-hud-grid" style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <div className="keyboard-hud-row"><kbd>Space</kbd> <span>保存标注</span></div>
              <div className="keyboard-hud-row"><kbd>Tab</kbd> <span>切换类别</span></div>
              <div className="keyboard-hud-row"><kbd>A</kbd> / <kbd>←</kbd> <span>上一张</span></div>
              <div className="keyboard-hud-row"><kbd>D</kbd> / <kbd>→</kbd> <span>下一张</span></div>
              <div className="keyboard-hud-row"><kbd>Ctrl</kbd>+<kbd>Z</kbd> <span>撤销顶点</span></div>
              {taskType === 'segmentation' && (
                <div className="keyboard-hud-row"><kbd>Enter</kbd> <span>闭合多边形</span></div>
              )}
            </div>
          </div>
        )}
      </div>

    </div>
  );
}
