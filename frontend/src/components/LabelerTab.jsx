import { useState, useEffect, useRef, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { apiFetch, apiService } from '../services/api';
import { checkSelfIntersection } from '../utils/geometry';
import LabelerCanvas from './LabelerCanvas';
import ApiConfigModal from './ApiConfigModal';
import AssetSidebar from './AssetSidebar';
import LidarPoint3DViewer from './LidarPoint3DViewer';
import { projectLidarToCamera, projectCameraToLidar } from './calibration';

// 引入高内聚解耦的子组件，满足 SOLID 设计模式
import LabelerSidebar from './LabelerSidebar';
import { CalibrationControlPanel, ExtrapolationHUD, SeqLockDiagnosticsHUD } from './Lidar3DControlPanel';
import KeyboardHelperHUD from './KeyboardHelperHUD';
import ProcessorTuningHUD from './ProcessorTuningHUD';
import ActiveLearningHUD from './ActiveLearningHUD';
import ConsensusDiagnosticsHUD from './ConsensusDiagnosticsHUD';
import './LabelerTab.css';

// 引入解耦后的自定义 Hooks
import { useCalibrationProjection } from '../hooks/useCalibrationProjection';
import { useLabelerAIPrediction } from '../hooks/useLabelerAIPrediction';
import { useTemporalExtrapolation } from '../hooks/useTemporalExtrapolation';
import { useWorkflowTargetFocus } from '../hooks/useWorkflowTargetFocus';
import { buildAnnotationStaticKey } from './labeler/canvasCacheKey';
import {
  canvasPointToNormalizedImagePoint,
  canvasRectToNormalizedBox,
  getCanvasViewportPoint,
  getImageFitTransform,
  normalizedToCanvasPoint
} from './labeler/canvasTransforms';
import { ANNOTATION_PROMPT_COPY, DEFAULT_ANNOTATION_LABEL, TASK_TYPE } from '../config/annotationTasks';

const EXPORT_READINESS_FORMATS = ['coco', 'yolo', 'imagenet', 'llava', 'sharegpt', 'webdataset'];

/**
 * 智能标定主标签页 Container 组件
 * 彻底重构：遵循 SOLID 原则，将臃肿的代码和复杂的子结构解耦为高内聚子组件。
 * 主组件专注于核心标定状态分配、画板重绘时序管理以及高频事件分发。
 */
export default function LabelerTab({
  selectedImage,
  images = [],
  onNavigateImage,
  onLabelSaved,
  showToast,
  showAlert,
  showPrompt,
  performanceMode
}) {
  const [taskType, setTaskType] = useState(TASK_TYPE.CLASSIFICATION);
  const [classLabel, setClassLabel] = useState('');          // 图像分类标签
  const [captionText, setCaptionText] = useState('');        // 多模态 Caption 描述
  const [vqaList, setVqaList] = useState([]);                // 多模态 VQA 列表
  const [vlmLoading, setVlmLoading] = useState(false);       // VLM API 加载状态

  // 在轨衍生算子调试参数与滤镜类型状态
  const [activeFilter, setActiveFilter] = useState('raw'); // 'raw' | 'dehaze' | 'histogram' | 'binarization'
  const [filterParams, setFilterParams] = useState({
    binarization_threshold: 127,
    dehazing_omega: 0.95,
    dehazing_tmin: 0.1
  });

  // Canvas 相关 Ref
  const canvasRef = useRef(null);
  const offscreenCanvasRef = useRef(null);
  const lastStaticKeyRef = useRef("");
  const lastSelectedImageIdRef = useRef(null);
  const imageRef = useRef(null);
  const drawCanvasRef = useRef(() => {});
  const handleSaveRef = useRef(null);
  const handlePrevImageRef = useRef(null);
  const handleNextImageRef = useRef(null);
  const handleClosePolygonRef = useRef(null);
  const lockRequestRef = useRef({ key: null, promise: null });
  const activeLockKeyRef = useRef(null);
  const conflictLockKeyRef = useRef(null);
  const lastLockEffectKeyRef = useRef(null);

  // 3D 联合标定框参数共享状态
  const [boxPos, setBoxPos] = useState({ x: 0.0, y: 0.0, z: -0.5 });
  const [boxSize, setBoxSize] = useState({ w: 1.2, h: 2.2, d: 1.5 });
  const [boxYaw, setBoxYaw] = useState(0.3);
  const [dragged3DVertexIndex, setDragged3DVertexIndex] = useState(-1);
  const [showPointCloudModal, setShowPointCloudModal] = useState(false);
  const [activeBoxLabel, setActiveBoxLabel] = useState('');
  const [exportReadinessMap, setExportReadinessMap] = useState({});
  const [exportReadinessLoading, setExportReadinessLoading] = useState(false);
  const [exportReadinessError, setExportReadinessError] = useState('');

  // 标定配置状态与估计 (由 Hook 接管)
  const {
    calibration,
    setCalibration,
    showCalibPanel,
    setShowCalibPanel,
    handleSaveCalibration,
    handleEstimate3D,
    get3DVerticesProjected
  } = useCalibrationProjection({
    selectedImage,
    showToast,
    boxPos,
    setBoxPos,
    boxSize,
    setBoxSize,
    boxYaw,
    setBoxYaw,
    imageRef,
    canvasRef
  });

  // 3D 时序外推 (由 Hook 接管)
  const {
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
  } = useTemporalExtrapolation({
    selectedImage,
    images,
    boxPos,
    boxSize,
    boxYaw,
    annotationLabel: activeBoxLabel,
    showToast
  });

  const [useCloudOpenCV, setUseCloudOpenCV] = useState(false); // 是否启用云端 OpenCV 真实滤波

  const [username] = useState(() => {
    const saved = localStorage.getItem('labeler_username');
    if (saved) return saved;
    const generated = 'user_' + Math.random().toString(36).substring(2, 8);
    localStorage.setItem('labeler_username', generated);
    return generated;
  });
  const [isReadOnly, setIsReadOnly] = useState(false);
  const [, setLockedByUser] = useState(null);
  const selectedImageId = selectedImage?.id;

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

  // 目标检测/实例分割标注列表: [{ label, box, polygon, is_ai, confidence }]
  const [bboxes, setBboxes] = useState([]);
  const [minConfidence, setMinConfidence] = useState(0.0); // AI 预标注最小置信度过滤门限

  // 视频抽帧时序标注追踪传播状态
  const [propagateFrames, setPropagateFrames] = useState(5);
  const [propagateLoading, setPropagateLoading] = useState(false);

  const [showKeyboardHelp, setShowKeyboardHelp] = useState(false); // 快捷键速查面板折叠控制
  const [polygonPoints, setPolygonPoints] = useState([]);     // 实例分割绘制中的多边形顶点 [{x, y}]
  const [isSemiAuto, setIsSemiAuto] = useState(false);
  const [semiAutoMode, setSemiAutoMode] = useState('bbox');   // 'bbox' or 'clicks'
  const [semiAutoClicks, setSemiAutoClicks] = useState([]);   // [{ x: float, y: float, is_foreground: boolean }]
  const [semiAutoAlgorithm, setSemiAutoAlgorithm] = useState('grabcut'); // 'grabcut' or 'sam'

  // 高级画布视图变焦与拖拽状态管理器
  const [zoom, setZoom] = useState(1.0);
  const [panOffset, setPanOffset] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const [lastPanPos, setLastPanPos] = useState({ x: 0, y: 0 });

  // 共享内存跨进程 SeqLock 并发诊断监测状态
  const [shmDiag, setShmDiag] = useState(null);

  useEffect(() => {
    const fetchDiagnostics = async () => {
      try {
        const res = await apiService.getShmDiagnostics();
        if (res && res.status === 'active') {
          setShmDiag(res);
        }
      } catch (err) {
        console.error("轮询共享内存 SeqLock 并发诊断大盘失败:", err);
      }
    };
    fetchDiagnostics();
    const timer = setInterval(fetchDiagnostics, 5000);
    return () => clearInterval(timer);
  }, []);

  // 物理阻尼惯性 Lerp 缓动控制器 Refs
  const targetZoomRef = useRef(1.0);
  const targetPanOffsetRef = useRef({ x: 0, y: 0 });
  const velocityRef = useRef({ x: 0, y: 0 });
  const isPanningRef = useRef(false);

  // 视口空间到物理图像空间的逆坐标转换，用于在任意缩放平移下保持高精度锚定
  const getUntransformedPos = (x, y) => {
    const canvas = canvasRef.current;
    if (!canvas) return { x, y };
    return getCanvasViewportPoint({
      x,
      y,
      canvasWidth: canvas.width,
      canvasHeight: canvas.height,
      zoom,
      panOffset
    });
  };

  // 运行后台半自动前景分割
  const runGrabCutInteraction = async (bbox, clicks) => {
    if (!selectedImage) return;
    try {
      showToast("正在运行后台半自动前景分割...", "info");
      const res = await apiService.grabcutInteract(selectedImage.id, bbox, clicks, semiAutoAlgorithm);
      if (res.status === 'success' && res.polygons && res.polygons.length > 0) {
        const canvas = canvasRef.current;
        const img = imageRef.current;
        const transform = getImageFitTransform(canvas, img);

        // 还原为图像上的物理视口坐标以供渲染和闭合
        const restoredPoints = res.polygons[0].map(pt => normalizedToCanvasPoint(pt[0], pt[1], transform));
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
  const {
    modelSource,
    setModelSource,
    modelPath,
    setModelPath,
    backbone,
    setBackbone,
    apiProvider,
    setApiProvider,
    aiLoading,
    modelsList,
    handleAIPredict
  } = useLabelerAIPrediction({
    selectedImage,
    taskType,
    setClassLabel,
    setBboxes,
    showToast
  });
  const [hoverPos, setHoverPos] = useState(null);



  // 多源标注共识审核状态与方法
  const [consensusReport, setConsensusReport] = useState(null);
  const [consensusLoading, setConsensusLoading] = useState(false);
  const [showConsensusOverlay, setShowConsensusOverlay] = useState(false);

  const runConsensusCheck = async () => {
    if (!selectedImage) return;
    setConsensusLoading(true);
    try {
      const res = await apiService.getImageConsensus(selectedImage.id);
      setConsensusReport(res);
      setShowConsensusOverlay(true);
      if (res.is_consensus) {
        showToast("✓ 多版本共识检测通过！无空间几何冲突。", "success");
      } else {
        showToast(`⚠️ 检测到 ${res.conflicts.length} 处标注版本冲突！`, "warning");
      }
    } catch (err) {
      showToast(`共识比对计算失败: ${err.message}`, "error");
    } finally {
      setConsensusLoading(false);
    }
  };

  const handleResolveConsensus = async (strategy) => {
    if (!selectedImage || !consensusReport) return;
    try {
      const res = await apiService.resolveImageConsensus(
        selectedImage.id,
        taskType,
        consensusReport.v1_version,
        consensusReport.v2_version,
        strategy,
        username
      );
      if (res.status === 'success') {
        showToast(`✓ 成功通过策略 [${strategy}] 融合/仲裁该图片标注！`, "success");
        const data = await apiService.getImageDetails(selectedImage.id);
        const annotations = data.annotations || [];
        setBboxes(annotations.map(ann => ({
          label: ann.label,
          box: ann.box,
          polygon: ann.polygon || null,
          is_ai: ann.is_ai_prelabeled === 1
        })));
        setConsensusReport(null);
        setShowConsensusOverlay(false);
      }
    } catch (err) {
      showToast(`仲裁决策提交失败: ${err.message}`, "error");
    }
  };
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

  // 载入图片已有的标注数据并同步锁定该图片资源
  useEffect(() => {
    if (!selectedImageId) return;

    const activeImageId = selectedImageId;
    const isImageChanged = lastSelectedImageIdRef.current !== activeImageId;
    lastSelectedImageIdRef.current = activeImageId;

    if (isImageChanged) {
      setImgLoaded(false);
      tileCacheRef.current = {};
      setZoom(1.0);
      setPanOffset({ x: 0, y: 0 });
      targetZoomRef.current = 1.0;
      targetPanOffsetRef.current = { x: 0, y: 0 };
      velocityRef.current = { x: 0, y: 0 };
    } else if (imageRef.current?.complete) {
      setImgLoaded(true);
    }

    setBboxes([]);
    setClassLabel('');
    setCaptionText('');
    setVqaList([]);
    setPolygonPoints([]);
    setIsPanning(false);
    setIsReadOnly(false);
    setLockedByUser(null);

    const currentTaskType = taskType; // 缓存当前的标注任务类型以做锁隔离

    const lockKey = `${activeImageId}:${currentTaskType}:${username}`;
    let isEffectActive = true;
    let lockAcquiredByThisEffect = false;

    if (lastLockEffectKeyRef.current !== lockKey) {
      conflictLockKeyRef.current = null;
      lastLockEffectKeyRef.current = lockKey;
    }

    const getLockPromise = () => {
      const currentRequest = lockRequestRef.current;
      if (currentRequest.key === lockKey && currentRequest.promise) {
        return currentRequest.promise;
      }

      const promise = apiService.lockImage(activeImageId, username, currentTaskType);
      lockRequestRef.current = { key: lockKey, promise };
      promise.finally(() => {
        if (lockRequestRef.current.key === lockKey && lockRequestRef.current.promise === promise) {
          lockRequestRef.current = { key: null, promise: null };
        }
      }).catch(() => {});
      return promise;
    };

    const initializeLockAndFetch = async () => {
      try {
        await getLockPromise();
        if (!isEffectActive) return;
        lockAcquiredByThisEffect = true;
        activeLockKeyRef.current = lockKey;
        conflictLockKeyRef.current = null;
        setIsReadOnly(false);
      } catch (err) {
        if (!isEffectActive) return;
        conflictLockKeyRef.current = lockKey;
        if (activeLockKeyRef.current === lockKey) {
          activeLockKeyRef.current = null;
        }
        setIsReadOnly(true);
        try {
          const status = await apiService.getImageLockStatus(activeImageId, currentTaskType);
          if (!isEffectActive) return;
          setLockedByUser(status.locked_by);
          showToast(`⚠️ 本图片 ${currentTaskType} 标定类别已被 [${status.locked_by}] 锁定！您处于只读预览状态。`, "warning");
        } catch (_) {
          if (!isEffectActive) return;
          showToast(`⚠️ 本图片 ${currentTaskType} 标定类别已被其他协作用户锁定。`, "warning");
        }
      }

      try {
        const data = await apiService.getImageDetails(activeImageId);
        const annotations = data.annotations || [];

        // 载入多模态数据
        const capAnn = annotations.find(ann => ann.annotation_type === 'caption');
        setCaptionText(capAnn ? (capAnn.text_payload || '') : '');

        const vqaAnns = annotations.filter(ann => ann.annotation_type === 'vqa');
        setVqaList(vqaAnns.map(ann => ({
          question: ann.label || '',
          answer: ann.text_payload || ''
        })));

        // 仅在切换新图片的瞬间，根据已有标注自动同步 taskType 模式
        let activeTaskType = currentTaskType;
        if (isImageChanged && annotations.length > 0) {
          activeTaskType = annotations[0].annotation_type;
          setTaskType(activeTaskType);
        }

        // 严格根据 activeTaskType 过滤渲染标注列表，避免跨模态数据混淆或覆盖
        if (activeTaskType === 'classification') {
          const classAnn = annotations.find(ann => ann.annotation_type === 'classification');
          setClassLabel(classAnn ? classAnn.label : '');
        } else {
          const modeAnnotations = annotations.filter(ann => ann.annotation_type === activeTaskType);
          setBboxes(modeAnnotations.map(ann => ({
            label: ann.label,
            box: ann.box, // [ymin, xmin, ymax, xmax]
            polygon: ann.polygon || null,
            is_ai: ann.is_ai_prelabeled === 1,
            confidence: ann.confidence !== undefined ? ann.confidence : 1.0
          })));
        }
      } catch (err) {
        console.error("加载已存标注出错:", err);
      }
    };

    initializeLockAndFetch();

    const handleBeforeUnload = () => {
      if (activeImageId && username && activeLockKeyRef.current === lockKey) {
        const url = `/api/images/${activeImageId}/unlock`;
        const payload = JSON.stringify({
          username: username,
          annotation_type: currentTaskType
        });
        const blob = new Blob([payload], { type: 'application/json' });
        navigator.sendBeacon(url, blob);
      }
    };
    window.addEventListener('beforeunload', handleBeforeUnload);

    return () => {
      isEffectActive = false;
      window.removeEventListener('beforeunload', handleBeforeUnload);
      if (lockAcquiredByThisEffect && activeLockKeyRef.current === lockKey) {
        activeLockKeyRef.current = null;
        apiService.unlockImage(activeImageId, username, currentTaskType).catch(err => {
        console.warn("自动解锁图片失败:", err);
      });
      }
    };
  }, [selectedImageId, username, showToast, taskType]);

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
        lastStaticKeyRef.current = "";
      }
    }

    // 2. 检查静态缓存状态 key 决定是否重绘静态离屏层
    const annotationStaticKey = buildAnnotationStaticKey(bboxes);
    const currentStaticKey = `${selectedImage?.id}_${taskType}_${zoom}_${panOffset.x}_${panOffset.y}_${annotationStaticKey}_${minConfidence}_${canvas.width}_${canvas.height}_${showConsensusOverlay}_${consensusReport ? consensusReport.consensus_score : 'none'}`;
    const offCtx = offscreenCanvas ? offscreenCanvas.getContext('2d') : ctx;

    if (offscreenCanvas && lastStaticKeyRef.current !== currentStaticKey) {
      offCtx.clearRect(0, 0, offscreenCanvas.width, offscreenCanvas.height);
      offCtx.fillStyle = '#06080d';
      offCtx.fillRect(0, 0, offscreenCanvas.width, offscreenCanvas.height);

      offCtx.strokeStyle = 'rgba(16, 185, 129, 0.03)';
      offCtx.lineWidth = 1;
      for (let i = 0; i < offscreenCanvas.width; i += 30) {
        offCtx.beginPath(); offCtx.moveTo(i, 0); offCtx.lineTo(i, offscreenCanvas.height); offCtx.stroke();
      }
      for (let j = 0; j < offscreenCanvas.height; j += 30) {
        offCtx.beginPath(); offCtx.moveTo(0, j); offCtx.lineTo(offscreenCanvas.width, j); offCtx.stroke();
      }

      offCtx.save();
      const cx = offscreenCanvas.width / 2;
      const cy = offscreenCanvas.height / 2;
      offCtx.translate(panOffset.x, panOffset.y);
      offCtx.translate(cx, cy);
      offCtx.scale(zoom, zoom);
      offCtx.translate(-cx, -cy);

      const scale = Math.min(offscreenCanvas.width / img.naturalWidth, offscreenCanvas.height / img.naturalHeight);
      const xOffset = (offscreenCanvas.width - img.naturalWidth * scale) / 2;
      const yOffset = (offscreenCanvas.height - img.naturalHeight * scale) / 2;

      // 实时应用在轨衍生算子链滤镜拟合 (60FPS 极速渲染)
      if (useCloudOpenCV) {
        offCtx.filter = 'none';
      } else if (activeFilter === 'dehaze') {
        offCtx.filter = `contrast(${1.1 + (filterParams.dehazing_omega - 0.5) * 0.8}) saturate(${1.0 + (filterParams.dehazing_omega - 0.5) * 0.4}) brightness(${1.0 - filterParams.dehazing_tmin * 0.5})`;
      } else if (activeFilter === 'histogram') {
        offCtx.filter = `contrast(${1.25 + (filterParams.dehazing_omega - 0.5) * 0.6}) brightness(${1.05 + (filterParams.dehazing_omega - 0.5) * 0.2}) saturate(1.1)`;
      } else if (activeFilter === 'binarization') {
        offCtx.filter = `grayscale(1) contrast(300) brightness(${1.0 - (filterParams.binarization_threshold - 127) / 127 * 0.4})`;
      } else {
        offCtx.filter = 'none';
      }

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

      // 绘制图像结束后重置滤镜，以防止影响之后的标注边框和立体线段渲染
      offCtx.filter = 'none';

      // 渲染已锁定的所有标注
      bboxes.forEach((bbox, idx) => {
        if (bbox.is_ai && bbox.confidence !== undefined && bbox.confidence < minConfidence) {
          return;
        }
        const isDriftWarning = bbox.is_ai && bbox.confidence !== undefined && bbox.confidence < 0.5;
        const [ymin, xmin, ymax, xmax] = bbox.box;
        const bx = xmin * (img.naturalWidth * scale) + xOffset;
        const by = ymin * (img.naturalHeight * scale) + yOffset;
        const bw = (xmax - xmin) * (img.naturalWidth * scale);
        const bh = (ymax - ymin) * (img.naturalHeight * scale);

        const breatheIntensity = 4 + Math.sin(Date.now() / 250) * 3;

        if (isDriftWarning) {
          offCtx.setLineDash([4, 4]);
        }

        if (bbox.polygon && bbox.polygon.length > 0) {
          offCtx.shadowBlur = breatheIntensity;
          offCtx.shadowColor = isDriftWarning ? 'rgba(239, 68, 68, 0.95)' : (bbox.is_ai ? 'rgba(239, 68, 68, 0.8)' : 'rgba(217, 184, 108, 0.8)');
          offCtx.beginPath();
          bbox.polygon.forEach((pt, i) => {
            const px = pt[0] * (img.naturalWidth * scale) + xOffset;
            const py = pt[1] * (img.naturalHeight * scale) + yOffset;
            if (i === 0) offCtx.moveTo(px, py);
            else offCtx.lineTo(px, py);
          });
          offCtx.closePath();
          offCtx.strokeStyle = isDriftWarning ? '#ef4444' : (bbox.is_ai ? 'rgba(239, 68, 68, 0.8)' : 'rgba(217, 184, 108, 0.8)');
          offCtx.lineWidth = 2.0 / zoom;
          offCtx.stroke();
          offCtx.shadowBlur = 0;
          offCtx.fillStyle = isDriftWarning ? 'rgba(239, 68, 68, 0.25)' : (bbox.is_ai ? 'rgba(239, 68, 68, 0.15)' : 'rgba(217, 184, 108, 0.15)');
          offCtx.fill();

          if (isDriftWarning) {
            offCtx.setLineDash([]);
          }

          const labelX = Math.min(...bbox.polygon.map(pt => pt[0] * (img.naturalWidth * scale) + xOffset));
          const labelY = Math.min(...bbox.polygon.map(pt => pt[1] * (img.naturalHeight * scale) + yOffset));
          offCtx.fillStyle = isDriftWarning ? '#ef4444' : (bbox.is_ai ? '#ef4444' : '#d9b86c');
          offCtx.font = `bold ${Math.max(10, 12 / zoom)}px sans-serif`;
          const labelText = isDriftWarning ? `⚠️ 漂移: ${bbox.label} (${bbox.confidence.toFixed(2)})` : `${bbox.label} [${idx + 1}]`;
          offCtx.fillText(labelText, labelX + 5, labelY + 16);
        } else {
          offCtx.shadowBlur = breatheIntensity;
          offCtx.shadowColor = isDriftWarning ? 'rgba(239, 68, 68, 0.95)' : (bbox.is_ai ? 'rgba(239, 68, 68, 0.8)' : 'rgba(99, 102, 241, 0.8)');
          offCtx.strokeStyle = isDriftWarning ? '#ef4444' : (bbox.is_ai ? '#ef4444' : '#6366f1');
          offCtx.lineWidth = 2.0 / zoom;
          offCtx.strokeRect(bx, by, bw, bh);
          offCtx.shadowBlur = 0;
          offCtx.fillStyle = isDriftWarning ? 'rgba(239, 68, 68, 0.2)' : (bbox.is_ai ? 'rgba(239, 68, 68, 0.1)' : 'rgba(99, 102, 241, 0.1)');
          offCtx.fillRect(bx, by, bw, bh);
          if (isDriftWarning) {
            offCtx.setLineDash([]);
          }

          const anchorLen = Math.max(6, 10 / zoom);
          offCtx.strokeStyle = isDriftWarning ? '#ef4444' : (bbox.is_ai ? '#ef4444' : '#6366f1');
          offCtx.lineWidth = 3.0 / zoom;

          offCtx.beginPath();
          offCtx.moveTo(bx, by + anchorLen); offCtx.lineTo(bx, by); offCtx.lineTo(bx + anchorLen, by);
          offCtx.stroke();
          offCtx.beginPath();
          offCtx.moveTo(bx + bw - anchorLen, by); offCtx.lineTo(bx + bw, by); offCtx.lineTo(bx + bw, by + anchorLen);
          offCtx.stroke();
          offCtx.beginPath();
          offCtx.moveTo(bx + bw, by + bh - anchorLen); offCtx.lineTo(bx + bw, by + bh); offCtx.lineTo(bx + bw - anchorLen, by + bh);
          offCtx.stroke();
          offCtx.beginPath();
          offCtx.moveTo(bx + anchorLen, by + bh); offCtx.lineTo(bx, by + bh); offCtx.lineTo(bx, by + bh - anchorLen);
          offCtx.stroke();

          offCtx.fillStyle = isDriftWarning ? '#ef4444' : (bbox.is_ai ? '#ef4444' : '#6366f1');
          offCtx.font = `bold ${Math.max(10, 12 / zoom)}px sans-serif`;
          const labelText = isDriftWarning ? `⚠️ 漂移: ${bbox.label} (${bbox.confidence.toFixed(2)})` : `${bbox.label} [${idx + 1}]`;
          offCtx.fillText(labelText, bx + 5, by + 16);
        }
      });

      // 多源共识双色重叠线框渲染
      if (showConsensusOverlay && consensusReport && consensusReport.diff_matrix) {
        consensusReport.diff_matrix.forEach((item) => {
          if (item.v1_annotation) {
            const ann = item.v1_annotation;
            const [ymin, xmin, ymax, xmax] = ann.box;
            const bx = xmin * (img.naturalWidth * scale) + xOffset;
            const by = ymin * (img.naturalHeight * scale) + yOffset;
            const bw = (xmax - xmin) * (img.naturalWidth * scale);
            const bh = (ymax - ymin) * (img.naturalHeight * scale);

            if (ann.polygon && ann.polygon.length > 0) {
              offCtx.beginPath();
              ann.polygon.forEach((pt, i) => {
                const px = pt[0] * (img.naturalWidth * scale) + xOffset;
                const py = pt[1] * (img.naturalHeight * scale) + yOffset;
                if (i === 0) offCtx.moveTo(px, py);
                else offCtx.lineTo(px, py);
              });
              offCtx.closePath();
              offCtx.strokeStyle = '#00f3ff';
              offCtx.lineWidth = 1.5 / zoom;
              offCtx.stroke();
              offCtx.fillStyle = 'rgba(0, 243, 255, 0.08)';
              offCtx.fill();
            } else {
              offCtx.strokeStyle = '#00f3ff';
              offCtx.lineWidth = 1.5 / zoom;
              offCtx.strokeRect(bx, by, bw, bh);
              offCtx.fillStyle = 'rgba(0, 243, 255, 0.05)';
              offCtx.fillRect(bx, by, bw, bh);
            }
            offCtx.fillStyle = '#00f3ff';
            offCtx.font = `${Math.max(9, 10 / zoom)}px sans-serif`;
            const ly = ann.polygon ? Math.min(...ann.polygon.map(pt => pt[1] * (img.naturalHeight * scale) + yOffset)) : by;
            const lx = ann.polygon ? Math.min(...ann.polygon.map(pt => pt[0] * (img.naturalWidth * scale) + xOffset)) : bx;
            offCtx.fillText(`V1: ${ann.label}`, lx + 2, ly - 2);
          }

          if (item.v2_annotation) {
            const ann = item.v2_annotation;
            const [ymin, xmin, ymax, xmax] = ann.box;
            const bx = xmin * (img.naturalWidth * scale) + xOffset;
            const by = ymin * (img.naturalHeight * scale) + yOffset;
            const bw = (xmax - xmin) * (img.naturalWidth * scale);
            const bh = (ymax - ymin) * (img.naturalHeight * scale);

            if (ann.polygon && ann.polygon.length > 0) {
              offCtx.beginPath();
              ann.polygon.forEach((pt, i) => {
                const px = pt[0] * (img.naturalWidth * scale) + xOffset;
                const py = pt[1] * (img.naturalHeight * scale) + yOffset;
                if (i === 0) offCtx.moveTo(px, py);
                else offCtx.lineTo(px, py);
              });
              offCtx.closePath();
              offCtx.strokeStyle = '#ffd700';
              offCtx.lineWidth = 1.5 / zoom;
              offCtx.stroke();
              offCtx.fillStyle = 'rgba(255, 215, 0, 0.08)';
              offCtx.fill();
            } else {
              offCtx.strokeStyle = '#ffd700';
              offCtx.lineWidth = 1.5 / zoom;
              offCtx.strokeRect(bx, by, bw, bh);
              offCtx.fillStyle = 'rgba(255, 215, 0, 0.05)';
              offCtx.fillRect(bx, by, bw, bh);
            }
            offCtx.fillStyle = '#ffd700';
            offCtx.font = `${Math.max(9, 10 / zoom)}px sans-serif`;
            const ly = ann.polygon ? Math.min(...ann.polygon.map(pt => pt[1] * (img.naturalHeight * scale) + yOffset)) : by;
            const lx = ann.polygon ? Math.min(...ann.polygon.map(pt => pt[0] * (img.naturalWidth * scale) + xOffset)) : bx;
            offCtx.fillText(`V2: ${ann.label}`, lx + 2, ly - 2);
          }
        });
      }

      offCtx.restore();
      lastStaticKeyRef.current = currentStaticKey;
    }

    if (offscreenCanvas && offCtx !== ctx) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(offscreenCanvas, 0, 0);
    }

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

    if (taskType === 'detection' && isDrawing) {
      ctx.strokeStyle = '#d9b86c';
      ctx.lineWidth = 1.5 / zoom;
      ctx.setLineDash([4, 4]);
      ctx.strokeRect(startPos.x, startPos.y, currentPos.x - startPos.x, currentPos.y - startPos.y);
      ctx.setLineDash([]);

      const tempW = Math.round(Math.abs(currentPos.x - startPos.x));
      const tempH = Math.round(Math.abs(currentPos.y - startPos.y));
      ctx.fillStyle = '#d9b86c';
      ctx.font = `bold ${Math.max(9, 11 / zoom)}px monospace`;
      const textX = Math.max(startPos.x, currentPos.x) + 5;
      const textY = Math.min(startPos.y, currentPos.y) - 5;
      ctx.fillText(`W:${tempW}px H:${tempH}px`, textX, textY);
    }

    if (taskType === 'segmentation' && polygonPoints.length > 0) {
      ctx.beginPath();
      polygonPoints.forEach((pt, i) => {
        if (i === 0) ctx.moveTo(pt.x, pt.y);
        else ctx.lineTo(pt.x, pt.y);
      });

      ctx.lineTo(currentPos.x, currentPos.y);

      const tempPts = [...polygonPoints, currentPos];
      const isCurrentSelfIntersecting = checkSelfIntersection(tempPts);
      ctx.strokeStyle = isCurrentSelfIntersecting ? '#ef4444' : '#d9b86c';
      ctx.lineWidth = 1.5 / zoom;
      ctx.setLineDash([4, 4]);
      ctx.stroke();
      ctx.setLineDash([]);

      polygonPoints.forEach((pt, i) => {
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 4 / zoom, 0, 2 * Math.PI);
        ctx.fillStyle = isCurrentSelfIntersecting ? '#ef4444' : (i === 0 ? '#ef4444' : '#d9b86c');
        ctx.fill();
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1 / zoom;
        ctx.stroke();

        if (i === 0) {
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, (4 + rippleAnimVal * 12) / zoom, 0, 2 * Math.PI);
          ctx.strokeStyle = isCurrentSelfIntersecting ? `rgba(239,68,68,${1 - rippleAnimVal})` : `rgba(168,85,247,${1 - rippleAnimVal})`;
          ctx.lineWidth = 1.5 / zoom;
          ctx.stroke();
        }
      });
    }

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

      const projBox = worldVertices.map(v => projectLidarToCamera(v, calibration));

      if (projBox.every(v => v.visible)) {
        const canvasPts = projBox.map(pt => ({
          x: pt.u * (img.naturalWidth * scale) + xOffset,
          y: pt.v * (img.naturalHeight * scale) + yOffset
        }));

        const drawEdge2D = (i, j, isDash = false) => {
          ctx.beginPath();
          ctx.moveTo(canvasPts[i].x, canvasPts[i].y);
          ctx.lineTo(canvasPts[j].x, canvasPts[j].y);
          if (isDash) ctx.setLineDash([2 / zoom, 2 / zoom]);
          else ctx.setLineDash([]);
          ctx.stroke();
        };

        ctx.strokeStyle = '#8db7e8';
        ctx.lineWidth = 1.5 / zoom;
        drawEdge2D(0, 1); drawEdge2D(1, 2); drawEdge2D(2, 3); drawEdge2D(3, 0);

        ctx.strokeStyle = '#d9b86c';
        ctx.lineWidth = 1.5 / zoom;
        drawEdge2D(4, 5, true); drawEdge2D(5, 6, true); drawEdge2D(6, 7, true); drawEdge2D(7, 4, true);

        ctx.strokeStyle = 'rgba(255, 255, 255, 0.5)';
        ctx.lineWidth = 1 / zoom;
        drawEdge2D(0, 4); drawEdge2D(1, 5); drawEdge2D(2, 6); drawEdge2D(3, 7);
        ctx.setLineDash([]);

        canvasPts.forEach((pt, k) => {
          ctx.beginPath();
          const isDraggingThis = dragged3DVertexIndex === k;
          ctx.arc(pt.x, pt.y, (isDraggingThis ? 7 : 4.5) / zoom, 0, 2 * Math.PI);
          ctx.fillStyle = isDraggingThis ? '#ef4444' : '#ffd700';
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 1 / zoom;
          ctx.fill();
          ctx.stroke();
        });
      }
    }

    // 绘制雷达时空视界边界透视对齐虚线锥体 (Lidar FOV Projection Cone)
    if (imageRef.current && calibration) {
      const img = imageRef.current;
      const fovPts3D = [
        { x: 0, y: 0, z: 0 },                       // 0: 雷达中心原点
        { x: -4.0, y: 10.0, z: calibration.groundZ }, // 1: 左下前视界极值点
        { x: 4.0, y: 10.0, z: calibration.groundZ },  // 2: 右下前视界极值点
        { x: -4.0, y: 10.0, z: 1.5 },                 // 3: 左上前视界极值点
        { x: 4.0, y: 10.0, z: 1.5 }                   // 4: 右上前视界极值点
      ];

      const projFov = fovPts3D.map(v => projectLidarToCamera(v, calibration));
      if (projFov.every(v => v.visible)) {
        const canvasFov = projFov.map(pt => ({
          x: pt.u * (img.naturalWidth * scale) + xOffset,
          y: pt.v * (img.naturalHeight * scale) + yOffset
        }));

        ctx.strokeStyle = 'rgba(34, 211, 238, 0.4)'; // 发光极客青
        ctx.lineWidth = 1.0 / zoom;
        ctx.setLineDash([4 / zoom, 4 / zoom]);

        // 绘制从雷达原点向四周发散的视锥棱线
        ctx.beginPath(); ctx.moveTo(canvasFov[0].x, canvasFov[0].y); ctx.lineTo(canvasFov[1].x, canvasFov[1].y); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(canvasFov[0].x, canvasFov[0].y); ctx.lineTo(canvasFov[2].x, canvasFov[2].y); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(canvasFov[0].x, canvasFov[0].y); ctx.lineTo(canvasFov[3].x, canvasFov[3].y); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(canvasFov[0].x, canvasFov[0].y); ctx.lineTo(canvasFov[4].x, canvasFov[4].y); ctx.stroke();

        // 绘制前方的视界对齐边框面
        ctx.beginPath();
        ctx.moveTo(canvasFov[1].x, canvasFov[1].y);
        ctx.lineTo(canvasFov[2].x, canvasFov[2].y);
        ctx.lineTo(canvasFov[4].x, canvasFov[4].y);
        ctx.lineTo(canvasFov[3].x, canvasFov[3].y);
        ctx.closePath();
        ctx.stroke();

        ctx.setLineDash([]);

        // 视界边框文字浮标
        ctx.fillStyle = 'rgba(34, 211, 238, 0.7)';
        ctx.font = `italic 8px monospace`;
        ctx.fillText("LIDAR FOV CALIBRATED SPATIAL BOUNDARY", canvasFov[1].x + 4, canvasFov[1].y - 4);
      }
    }

    ctx.restore();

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
        ctx.textAlign = 'start';
      }
    }
  };
  drawCanvasRef.current = drawCanvas;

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
          drawCanvasRef.current();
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
    drawCanvasRef.current();
  }, [bboxes, imgLoaded, isDrawing, startPos, currentPos, polygonPoints, taskType, rippleAnimVal, zoom, panOffset, boxPos, boxSize, boxYaw, showConsensusOverlay, consensusReport, dragged3DVertexIndex, calibration]);

  // 物理阻尼惯性 Lerp 缓动动力学驱动器
  useEffect(() => {
    let animationFrameId;

    const tick = () => {
      if (!isPanningRef.current) {
        const vx = velocityRef.current.x;
        const vy = velocityRef.current.y;

        if (Math.abs(vx) > 0.05 || Math.abs(vy) > 0.05) {
          targetPanOffsetRef.current = {
            x: targetPanOffsetRef.current.x + vx,
            y: targetPanOffsetRef.current.y + vy
          };
          velocityRef.current = {
            x: vx * 0.88,
            y: vy * 0.88
          };
        } else {
          velocityRef.current = { x: 0, y: 0 };
        }
      }

      const currentZoom = zoom;
      const currentPan = panOffset;
      const tZoom = targetZoomRef.current;
      const tPan = targetPanOffsetRef.current;

      const lerpFactor = 0.15;

      const nextZoom = currentZoom + (tZoom - currentZoom) * lerpFactor;
      const nextPanX = currentPan.x + (tPan.x - currentPan.x) * lerpFactor;
      const nextPanY = currentPan.y + (tPan.y - currentPan.y) * lerpFactor;

      const zoomDiff = Math.abs(nextZoom - currentZoom);
      const panDiff = Math.max(Math.abs(nextPanX - currentPan.x), Math.abs(nextPanY - currentPan.y));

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
    const transform = getImageFitTransform(canvas, img);

    const normalizedPoints = polygonPoints.map(p => {
      const normalizedPoint = canvasPointToNormalizedImagePoint(p, transform);
      return [normalizedPoint.x, normalizedPoint.y];
    });

    const xs = normalizedPoints.map(p => p[0]);
    const ys = normalizedPoints.map(p => p[1]);
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);
    const box = [minY, minX, maxY, maxX];

    showPrompt("输入标注类别", ANNOTATION_PROMPT_COPY[TASK_TYPE.SEGMENTATION], activeBoxLabel || DEFAULT_ANNOTATION_LABEL, (labelInput) => {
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
        handleSaveRef.current?.();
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
        handlePrevImageRef.current?.();
      } else if (!isInputActive && e.key === 'ArrowRight') {
        e.preventDefault();
        handleNextImageRef.current?.();
      } else if (taskType === 'segmentation') {
        if (polygonPoints.length >= 3 && (e.key === 'Enter' || e.key === 'Escape')) {
          e.preventDefault();
          handleClosePolygonRef.current?.();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [polygonPoints, bboxes, taskType, showToast]);

  useEffect(() => {
    if (!showPointCloudModal) return undefined;

    const previousOverflow = document.body.style.overflow;
    const handleModalKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        setShowPointCloudModal(false);
      }
    };

    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', handleModalKeyDown);

    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleModalKeyDown);
    };
  }, [showPointCloudModal]);

  const handleWheel = (e) => {
    if (taskType === TASK_TYPE.CLASSIFICATION) return;
    e.preventDefault();

    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;

    const zoomFactor = 1.15;
    let newTargetZoom = targetZoomRef.current;
    if (e.deltaY < 0) {
      newTargetZoom = Math.min(newTargetZoom * zoomFactor, 10.0);
    } else {
      newTargetZoom = Math.max(newTargetZoom / zoomFactor, 0.5);
    }

    if (newTargetZoom === targetZoomRef.current) return;

    const cx = canvas.width / 2;
    const cy = canvas.height / 2;

    const oldZoom = targetZoomRef.current;
    const oldPanX = targetPanOffsetRef.current.x;
    const oldPanY = targetPanOffsetRef.current.y;

    const newPanX = mouseX - cx - (mouseX - cx - oldPanX) * (newTargetZoom / oldZoom);
    const newPanY = mouseY - cy - (mouseY - cy - oldPanY) * (newTargetZoom / oldZoom);

    targetZoomRef.current = newTargetZoom;
    targetPanOffsetRef.current = { x: newPanX, y: newPanY };
  };

  const resetView = () => {
    targetZoomRef.current = 1.0;
    targetPanOffsetRef.current = { x: 0, y: 0 };
    velocityRef.current = { x: 0, y: 0 };
    setIsPanning(false);
    isPanningRef.current = false;
    showToast("画布缩放与平移视图已成功还原", "info");
  };

  const handleMouseDown = (e) => {
    if (taskType === TASK_TYPE.CLASSIFICATION) return;

    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    const { x: tx, y: ty } = getUntransformedPos(x, y);

    if (e.button === 0 && !e.altKey) {
      const pt3dInfo = get3DVerticesProjected();
      if (pt3dInfo) {
        const { canvasPts } = pt3dInfo;
        const touchRadius = 8 / zoom;
        for (let k = 0; k < canvasPts.length; k++) {
          const dist = Math.hypot(canvasPts[k].x - tx, canvasPts[k].y - ty);
          if (dist < touchRadius) {
            setDragged3DVertexIndex(k);
            showToast(`已捕获 3D BBox 控制点 [${k}] 开始联动调整`, "info");
            return;
          }
        }
      }
    }

    if (e.button === 0 && e.altKey) {
      const img = imageRef.current;
      if (!img) return;

      const transform = getImageFitTransform(canvas, img);
      const { x: nx, y: ny } = canvasPointToNormalizedImagePoint({ x: tx, y: ty }, transform, { clamp: false });

      const lidarPos = projectCameraToLidar(nx, ny, calibration);
      setBoxPos(p => ({
        ...p,
        x: lidarPos.x,
        y: lidarPos.y
      }));
      showToast(`已反投影更新 3D BBox 中心到雷达平面: X=${lidarPos.x.toFixed(2)}m, Y=${lidarPos.y.toFixed(2)}m`, "success");
      return;
    }

    if (isReadOnly && e.button !== 2) {
      showToast("⚠️ 当前为只读预览模式，无法执行绘制。图片目前正被其他协作用户锁定。", "warning");
      return;
    }

    if (e.button === 2) {
      setIsPanning(true);
      isPanningRef.current = true;
      setLastPanPos({ x, y });
      velocityRef.current = { x: 0, y: 0 };
      return;
    }

    if (taskType === 'segmentation' && isSemiAuto) {
      if (semiAutoMode === 'bbox') {
        setIsDrawing(true);
        setStartPos({ x: tx, y: ty });
        setCurrentPos({ x: tx, y: ty });
      } else if (semiAutoMode === 'clicks') {
        const img = imageRef.current;
        const transform = getImageFitTransform(canvas, img);
        const { x: nx, y: ny } = canvasPointToNormalizedImagePoint({ x: tx, y: ty }, transform, { clamp: false });

        const isForeground = !e.shiftKey && !e.ctrlKey;
        const newClick = { x: nx, y: ny, is_foreground: isForeground };
        const updatedClicks = [...semiAutoClicks, newClick];
        setSemiAutoClicks(updatedClicks);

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

    setHoverPos({ x, y });

    if (dragged3DVertexIndex !== -1) {
      const img = imageRef.current;
      if (!img) return;
      const { x: tx, y: ty } = getUntransformedPos(x, y);

      const transform = getImageFitTransform(canvas, img);
      const { x: nx, y: ny } = canvasPointToNormalizedImagePoint({ x: tx, y: ty }, transform, { clamp: false });

      const pt3dInfo = get3DVerticesProjected();
      if (pt3dInfo) {
        const { worldVertices } = pt3dInfo;
        const targetZ = worldVertices[dragged3DVertexIndex].z;
        const newLidarPos = projectCameraToLidar(nx, ny, { ...calibration, groundZ: targetZ });

        const dx = newLidarPos.x - worldVertices[dragged3DVertexIndex].x;
        const dy = newLidarPos.y - worldVertices[dragged3DVertexIndex].y;

        setBoxPos(p => ({
          ...p,
          x: p.x + dx,
          y: p.y + dy
        }));
      }
      return;
    }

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

    const { x: tx, y: ty } = getUntransformedPos(x, y);

    let finalTx = tx;
    let finalTy = ty;

    if (taskType === 'segmentation' && !isSemiAuto) {
      const img = imageRef.current;
      const snapRadius = 8 / zoom;
      let foundSnap = false;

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
              t = Math.max(0, Math.min(1, t));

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
    if (dragged3DVertexIndex !== -1) {
      setDragged3DVertexIndex(-1);
      showToast("3D BBox 联动对齐微调已完成并应用", "success");
      return;
    }

    if (e.button === 2) {
      setIsPanning(false);
      isPanningRef.current = false;
      return;
    }

    const canvas = canvasRef.current;
    const img = imageRef.current;

    if (taskType === 'segmentation' && isSemiAuto && semiAutoMode === 'bbox' && isDrawing) {
      setIsDrawing(false);
      const rect = canvas.getBoundingClientRect();
      const { x: tx, y: ty } = getUntransformedPos(e.clientX - rect.left, e.clientY - rect.top);

      const x1 = Math.min(startPos.x, tx);
      const y1 = Math.min(startPos.y, ty);
      const x2 = Math.max(startPos.x, tx);
      const y2 = Math.max(startPos.y, ty);

      if (x2 - x1 < 8 || y2 - y1 < 8) return;

      const transform = getImageFitTransform(canvas, img);
      const [ymin, xmin, ymax, xmax] = canvasRectToNormalizedBox(startPos, { x: tx, y: ty }, transform);

      runGrabCutInteraction([ymin, xmin, ymax, xmax], null);
      return;
    }

    if (taskType !== 'detection' || !isDrawing) return;
    setIsDrawing(false);

    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;

    const { x: tx, y: ty } = getUntransformedPos(x, y);

    const x1 = Math.min(startPos.x, tx);
    const y1 = Math.min(startPos.y, ty);
    const x2 = Math.max(startPos.x, tx);
    const y2 = Math.max(startPos.y, ty);

    if (x2 - x1 < 8 || y2 - y1 < 8) return;

    const transform = getImageFitTransform(canvas, img);
    const [ymin, xmin, ymax, xmax] = canvasRectToNormalizedBox(startPos, { x: tx, y: ty }, transform);

    showPrompt("输入标注类别", ANNOTATION_PROMPT_COPY[TASK_TYPE.DETECTION], activeBoxLabel || DEFAULT_ANNOTATION_LABEL, (labelInput) => {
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

  // 视频抽帧标注时序追踪传播方法
  const handlePropagate = async () => {
    if (!selectedImage || !images.length) return;
    const currentIndex = images.findIndex(img => img.id === selectedImage.id);
    if (currentIndex === -1) return;

    const targetImages = images.slice(currentIndex + 1, currentIndex + 1 + propagateFrames);
    if (targetImages.length === 0) {
      showToast("没有后续图片帧可供传播追踪", "warning");
      return;
    }

    const targetImageIds = targetImages.map(img => img.id);
    setPropagateLoading(true);
    try {
      const res = await apiService.propagateVideoAnnotations(selectedImage.id, targetImageIds, taskType);
      showToast(`✓ 时序标注跨帧传播成功！已自动追踪生成 ${res.propagated_count} 张后续帧的标注数据。`, "success");
    } catch (err) {
      showToast(`跨帧追踪传播失败: ${err.message}`, "error");
    } finally {
      setPropagateLoading(false);
    }
  };

  // 保存标注结果
  const refreshExportReadiness = useCallback(async () => {
    setExportReadinessLoading(true);
    setExportReadinessError('');
    try {
      const reports = await Promise.all(
        EXPORT_READINESS_FORMATS.map(async (format) => [
          format,
          await apiService.getExportReadiness(format)
        ])
      );
      setExportReadinessMap(Object.fromEntries(reports));
    } catch (err) {
      setExportReadinessError(err.message || 'Failed to check export readiness');
    } finally {
      setExportReadinessLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshExportReadiness();
  }, [refreshExportReadiness, images.length]);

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
      refreshExportReadiness();
    } catch (err) {
      showToast(`保存失败: ${err.message}`, "error");
    }
  };

  const handleSaveVlm = async () => {
    if (!selectedImage) return;
    if (isReadOnly) {
      showToast("⚠️ 当前处于只读模式，无法保存修改。图片正被其他用户编辑占用。", "error");
      return;
    }

    try {
      const captionAnns = [{
        label: 'vlm_caption',
        box: null,
        polygon: null,
        is_ai: false,
        confidence: 1.0,
        text_payload: captionText
      }];
      await apiService.saveAnnotations(selectedImage.id, 'caption', captionAnns, username);

      const vqaAnns = vqaList.map(item => ({
        label: item.question,
        box: null,
        polygon: null,
        is_ai: false,
        confidence: 1.0,
        text_payload: item.answer
      }));
      await apiService.saveAnnotations(selectedImage.id, 'vqa', vqaAnns, username);

      showToast("多模态 Caption 与 VQA 数据已成功保存入库！", "success");
      refreshExportReadiness();
    } catch (err) {
      showToast(`保存多模态标注失败: ${err.message}`, "error");
    }
  };

  const handleAiVlmPrelabel = async (mode, question = null) => {
    if (!selectedImage) return;
    setVlmLoading(true);
    try {
      showToast(`正在调用云端 VLM 自动生成 ${mode === 'caption' ? '图像详细描述' : '视觉问答对'}...`, "info");
      const providerToUse = apiProvider || 'openai';
      const res = await apiService.vlmPrelabel(selectedImage.id, mode, question, providerToUse);
      if (res.status === 'success') {
        if (mode === 'caption') {
          setCaptionText(res.text_payload);
          showToast("✓ 图像描述 (Caption) 生成完成！已载入编辑区。", "success");
        } else {
          const newVqa = { question: res.label, answer: res.text_payload };
          setVqaList(prev => [...prev, newVqa]);
          showToast(`✓ 问答对 [${res.label}] 生成完成！已载入编辑区。`, "success");
        }
        refreshExportReadiness();
      }
    } catch (err) {
      showToast(`VLM 自动标注失败: ${err.message}`, "error");
    } finally {
      setVlmLoading(false);
    }
  };

  const handleExport = async (format) => {
    try {
      setExportReadinessLoading(true);
      setExportReadinessError('');
      let readiness;
      try {
        readiness = await apiService.getExportReadiness(format);
        setExportReadinessMap(prev => ({ ...prev, [format]: readiness }));
      } finally {
        setExportReadinessLoading(false);
      }
      if (readiness && !readiness.ready) {
        const blocker = readiness.blockers?.[0] || `No usable samples for ${format.toUpperCase()} export.`;
        showToast(`瀵煎嚭棰勬鏈€氳繃: ${blocker}`, "error");
        return;
      }
      showToast(`正在后台为您拉起 ${format.toUpperCase()} 格式的数据集打包任务...`, "info");
      const data = await apiService.startExportDataset(format);
      if (data.status !== "success" || !data.task_id) {
        throw new Error(data.message || "无法拉起导出任务");
      }

      const taskId = data.task_id;

      const pollInterval = setInterval(async () => {
        try {
          const statusRes = await apiFetch(`/api/export-dataset/status?task_id=${taskId}`);
          if (!statusRes.ok) {
            clearInterval(pollInterval);
            showToast(`获取打包状态失败`, "error");
            return;
          }
          const statusData = await statusRes.json();
          if (statusData.status === "completed") {
            clearInterval(pollInterval);
            showToast("🎉 数据集打包完成，已开始下载 ZIP！", "success");
            const downloadResponse = await apiFetch(`/api/export-dataset/download?task_id=${taskId}`);
            if (!downloadResponse.ok) {
              throw new Error(`下载数据集失败，状态码: ${downloadResponse.status}`);
            }
            const blobUrl = URL.createObjectURL(await downloadResponse.blob());
            const anchor = document.createElement('a');
            anchor.href = blobUrl;
            anchor.download = `${format}_dataset.zip`;
            anchor.click();
            URL.revokeObjectURL(blobUrl);
          } else if (statusData.status === "failed") {
            clearInterval(pollInterval);
            showToast(`打包任务执行失败: ${statusData.message}`, "error");
          } else {
            showToast(`数据集压缩打包中 (${statusData.progress}%): ${statusData.message}`, "info");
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

  handleSaveRef.current = handleSave;
  handlePrevImageRef.current = handlePrevImage;
  handleNextImageRef.current = handleNextImage;
  handleClosePolygonRef.current = handleClosePolygon;
  useWorkflowTargetFocus('labeler', `${taskType}-${exportReadinessLoading}`);

  return (
    <div className={`labeler-container ${taskType === '3d_lidar' ? 'labeler-container-3d' : ''}`} data-workflow-section="asset_annotation">

      {/* 左侧控制：AI 预标注配置 (已抽取高解耦子组件) */}
      <LabelerSidebar
        modelSource={modelSource}
        setModelSource={setModelSource}
        captionText={captionText}
        setCaptionText={setCaptionText}
        vqaList={vqaList}
        setVqaList={setVqaList}
        handleSaveVlm={handleSaveVlm}
        handleAiVlmPrelabel={handleAiVlmPrelabel}
        vlmLoading={vlmLoading}
        apiProvider={apiProvider}
        setApiProvider={setApiProvider}
        modelPath={modelPath}
        setModelPath={setModelPath}
        modelsList={modelsList}
        backbone={backbone}
        setBackbone={setBackbone}
        handleAIPredict={handleAIPredict}
        aiLoading={aiLoading}
        selectedImage={selectedImage}
        taskType={taskType}
        setTaskType={setTaskType}
        setPolygonPoints={setPolygonPoints}
        isSemiAuto={isSemiAuto}
        setIsSemiAuto={setIsSemiAuto}
        semiAutoMode={semiAutoMode}
        setSemiAutoMode={setSemiAutoMode}
        semiAutoClicks={semiAutoClicks}
        setSemiAutoClicks={setSemiAutoClicks}
        semiAutoAlgorithm={semiAutoAlgorithm}
        setSemiAutoAlgorithm={setSemiAutoAlgorithm}
        classLabel={classLabel}
        setClassLabel={setClassLabel}
        activeBoxLabel={activeBoxLabel}
        setActiveBoxLabel={setActiveBoxLabel}
        boxSize={boxSize}
        setBoxSize={setBoxSize}
        polygonPoints={polygonPoints}
        isReadOnly={isReadOnly}
        setShowConfigModal={setShowConfigModal}
        loadApiSettings={loadApiSettings}
        images={images}
        propagateFrames={propagateFrames}
        setPropagateFrames={setPropagateFrames}
        handlePropagate={handlePropagate}
        propagateLoading={propagateLoading}
        filterTuningPanel={
          <ProcessorTuningHUD
            showToast={showToast}
            activeFilter={activeFilter}
            setActiveFilter={setActiveFilter}
            onFilterChange={(mode, updatedParams, cloudEnabled) => {
              setFilterParams(updatedParams);
              if (cloudEnabled !== undefined) setUseCloudOpenCV(cloudEnabled);
              drawCanvas();
            }}
            useCloudOpenCV={useCloudOpenCV}
          />
        }
      />

      {/* 中间 Canvas 标注视口 */}
      {taskType === '3d_lidar' ? (
        <div className="labeler-3d-workspace">
          {/* 左侧：2D 监控图片视口，用于辅助标定，并在其上绘制 3D 投影框 */}
          <div className="glass-panel labeler-3d-camera-panel">
            <div className="labeler-3d-panel-header">
              <div>
                <span className="labeler-3d-panel-title">相机投影视图</span>
                <span className="labeler-3d-panel-hint">Alt + 左键可将 3D BBox 反投影到目标中心</span>
              </div>
              <button
                type="button"
                className="btn-secondary labeler-3d-compact-btn"
                onClick={() => setShowCalibPanel(p => !p)}
              >
                <span>{showCalibPanel ? '隐藏标定' : '标定微调'}</span>
              </button>
            </div>

            {showCalibPanel && (
              <CalibrationControlPanel
                calibration={calibration}
                setCalibration={setCalibration}
                handleSaveCalibration={handleSaveCalibration}
              />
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
              useCloudOpenCV={useCloudOpenCV}
              activeFilter={activeFilter}
              filterParams={filterParams}
            />
          </div>

          {/* 右侧：3D 激光点云交互视口 (已抽取高解耦子组件) */}
          <div className="glass-panel labeler-pointcloud-launch-card">
            <div className="labeler-pointcloud-launch-copy">
              <span className="labeler-pointcloud-kicker">点云精修</span>
              <h3>点云标注工作台</h3>
              <p>
                WebGL 点云、3D BBox 参数、轨迹外推和诊断面板已移入独立工作台，
                使用时打开，避免主标注页被参数面板挤压。
              </p>
            </div>

            <div className="labeler-pointcloud-summary-grid" aria-label="当前 3D BBox 参数摘要">
              <div>
                <span>中心 X/Y/Z</span>
                <strong>{boxPos.x.toFixed(2)} / {boxPos.y.toFixed(2)} / {boxPos.z.toFixed(2)}</strong>
              </div>
              <div>
                <span>尺寸 宽/长/高</span>
                <strong>{boxSize.w.toFixed(1)} / {boxSize.h.toFixed(1)} / {boxSize.d.toFixed(1)}</strong>
              </div>
              <div>
                <span>车辆主偏航角</span>
                <strong>{Math.round(boxYaw * (180 / Math.PI))}°</strong>
              </div>
              <div>
                <span>地面吸附</span>
                <strong>工作台内可调</strong>
              </div>
            </div>

            <div className="labeler-pointcloud-actions">
              <button
                type="button"
                className="btn-primary labeler-pointcloud-open-btn"
                onClick={() => setShowPointCloudModal(true)}
              >
                打开点云标注工作台
              </button>
              <span className="labeler-pointcloud-note">
                打开后可继续保存 3D 标注，不会改变当前图片或锁状态。
              </span>
            </div>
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
          useCloudOpenCV={useCloudOpenCV}
          activeFilter={activeFilter}
          filterParams={filterParams}
        />
      )}

      {/* 右侧面板：已存标注与导出 (已抽取高解耦子组件) */}
      <AssetSidebar
        selectedImage={selectedImage}
        taskType={taskType}
        classLabel={classLabel}
        bboxes={bboxes}
        setBboxes={setBboxes}
        showToast={showToast}
        handleExport={handleExport}
        exportReadinessMap={exportReadinessMap}
        exportReadinessLoading={exportReadinessLoading}
        exportReadinessError={exportReadinessError}
        onRefreshExportReadiness={refreshExportReadiness}
        minConfidence={minConfidence}
        setMinConfidence={setMinConfidence}
        onClearLowConfAI={handleClearLowConfAI}
        onAcceptAllAI={handleAcceptAllAI}
        onEstimate3D={handleEstimate3D}
        consensusReport={consensusReport}
        consensusLoading={consensusLoading}
        runConsensusCheck={runConsensusCheck}
        showConsensusOverlay={showConsensusOverlay}
        setShowConsensusOverlay={setShowConsensusOverlay}
        onResolveConsensus={handleResolveConsensus}
      />

      {/* Cloud API settings modal (已抽取高解耦子组件) */}
      <ApiConfigModal
        showConfigModal={showConfigModal}
        setShowConfigModal={setShowConfigModal}
        apiConfig={apiConfig}
        setApiConfig={setApiConfig}
        saveConfigLoading={saveConfigLoading}
        handleSaveApiSettings={handleSaveApiSettings}
      />

      {showPointCloudModal && createPortal((
        <div
          className="pointcloud-modal-backdrop"
          role="presentation"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) {
              setShowPointCloudModal(false);
            }
          }}
        >
          <section
            className="pointcloud-modal-shell"
            role="dialog"
            aria-modal="true"
            aria-labelledby="pointcloud-modal-title"
          >
            <div className="pointcloud-modal-header">
              <div>
                <span className="pointcloud-modal-kicker">3D LIDAR</span>
                <h3 id="pointcloud-modal-title">点云标注工作台</h3>
                <p>拖拽旋转、滚轮缩放，使用右侧参数面板完成 3D BBox 精修。</p>
              </div>
              <button
                type="button"
                className="btn-secondary pointcloud-modal-close"
                onClick={() => setShowPointCloudModal(false)}
                aria-label="关闭点云标注工作台"
              >
                关闭
              </button>
            </div>

            <div className="pointcloud-modal-body">
              <LidarPoint3DViewer
                showToast={showToast}
                boxPos={boxPos}
                setBoxPos={setBoxPos}
                boxSize={boxSize}
                setBoxSize={setBoxSize}
                boxYaw={boxYaw}
                setBoxYaw={setBoxYaw}
                imageId={selectedImage?.id}
                annotationLabel={activeBoxLabel}
                calibration={calibration}
                setCalibration={setCalibration}
                performanceMode={performanceMode}
              />

              <div className="pointcloud-modal-aux">
                <ExtrapolationHUD
                  extrapolateFrames={extrapolateFrames}
                  setExtrapolateFrames={setExtrapolateFrames}
                  extrapolateVLong={extrapolateVLong}
                  setExtrapolateVLong={setExtrapolateVLong}
                  extrapolateVLat={extrapolateVLat}
                  setExtrapolateVLat={setExtrapolateVLat}
                  handleTemporalExtrapolate={handleTemporalExtrapolate}
                  isExtrapolating={isExtrapolating}
                  modelType={modelType}
                  setModelType={setModelType}
                  qNoise={qNoise}
                  setQNoise={setQNoise}
                  rNoise={rNoise}
                  setRNoise={setRNoise}
                  extrapolateALong={extrapolateALong}
                  setExtrapolateALong={setExtrapolateALong}
                  extrapolateALat={extrapolateALat}
                  setExtrapolateALat={setExtrapolateALat}
                />

                <SeqLockDiagnosticsHUD shmDiag={shmDiag} />
              </div>
            </div>
          </section>
        </div>
      ), document.body)}

      {/* 快捷键全局 HUD 指示大盘 */}
      <KeyboardHelperHUD
        showKeyboardHelp={showKeyboardHelp}
        setShowKeyboardHelp={setShowKeyboardHelp}
        taskType={taskType}
      />



      {/* 主动学习（Active Learning）在线去重与置信度动态聚类可视化大盘 */}
      <ActiveLearningHUD showToast={showToast} />

      {/* 多人协作共识仲裁与时序版本回滚大盘 */}
      <ConsensusDiagnosticsHUD
        imageId={selectedImage?.id}
        showToast={showToast}
        onResolveConsensus={onLabelSaved}
      />

    </div>
  );
}
