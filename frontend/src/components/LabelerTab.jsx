import React, { useState, useEffect, useRef } from 'react';
import { apiService } from '../services/api';
import { checkSelfIntersection } from '../utils/geometry';
import LabelerCanvas from './LabelerCanvas';
import ApiConfigModal from './ApiConfigModal';
import AssetSidebar from './AssetSidebar';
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
  
  // 目标检测/实例分割标注列表: [{ label: 'dog', box: [ymin, xmin, ymax, xmax], polygon: [[x, y], ...], is_ai: false }]
  const [bboxes, setBboxes] = useState([]);
  const [activeBoxLabel, setActiveBoxLabel] = useState('');   // 当前画好的框填写的标签
  const [polygonPoints, setPolygonPoints] = useState([]);     // 实例分割绘制中的多边形顶点 [{x, y}]

  // 高级画布视图变焦与拖拽状态管理器
  const [zoom, setZoom] = useState(1.0);
  const [panOffset, setPanOffset] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const [lastPanPos, setLastPanPos] = useState({ x: 0, y: 0 });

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
  
  // Canvas 相关 Ref
  const canvasRef = useRef(null);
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

  // 载入图片已有的标注数据
  useEffect(() => {
    if (!selectedImage) return;
    setImgLoaded(false);
    setBboxes([]);
    setClassLabel('');
    setPolygonPoints([]);
    setZoom(1.0);
    setPanOffset({ x: 0, y: 0 });
    setIsPanning(false);
    
    const fetchDetails = async () => {
      try {
        const data = await apiService.getImageDetails(selectedImage.id);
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
    
    fetchDetails();
  }, [selectedImage]);

  // 绘制 Canvas 核心渲染
  const drawCanvas = () => {
    const canvas = canvasRef.current;
    if (!canvas || !imgLoaded || !imageRef.current) return;
    const ctx = canvas.getContext('2d');
    const img = imageRef.current;
    
    // 清屏
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    
    // 填充极具暗黑科技感的底色，作为视口背景
    ctx.fillStyle = '#06080d';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    
    // 绘制淡淡的赛博示波器网格线，增加高级工艺质感
    ctx.strokeStyle = 'rgba(16, 185, 129, 0.03)';
    ctx.lineWidth = 1;
    for (let i = 0; i < canvas.width; i += 30) {
      ctx.beginPath(); ctx.moveTo(i, 0); ctx.lineTo(i, canvas.height); ctx.stroke();
    }
    for (let j = 0; j < canvas.height; j += 30) {
      ctx.beginPath(); ctx.moveTo(0, j); ctx.lineTo(canvas.width, j); ctx.stroke();
    }

    ctx.save();
    
    // 实施以 Canvas 中心为轴的缩放与平移变换
    const cx = canvas.width / 2;
    const cy = canvas.height / 2;
    ctx.translate(panOffset.x, panOffset.y);
    ctx.translate(cx, cy);
    ctx.scale(zoom, zoom);
    ctx.translate(-cx, -cy);
    
    // 计算适应度
    const scale = Math.min(canvas.width / img.naturalWidth, canvas.height / img.naturalHeight);
    const xOffset = (canvas.width - img.naturalWidth * scale) / 2;
    const yOffset = (canvas.height - img.naturalHeight * scale) / 2;
    
    // 画原图
    ctx.drawImage(img, xOffset, yOffset, img.naturalWidth * scale, img.naturalHeight * scale);
    
    // 渲染所有已有的框/多边形
    bboxes.forEach((bbox, idx) => {
      const [ymin, xmin, ymax, xmax] = bbox.box;
      
      const bx = xmin * (img.naturalWidth * scale) + xOffset;
      const by = ymin * (img.naturalHeight * scale) + yOffset;
      const bw = (xmax - xmin) * (img.naturalWidth * scale);
      const bh = (ymax - ymin) * (img.naturalHeight * scale);
      
      if (bbox.polygon && bbox.polygon.length > 0) {
        // 绘制多边形
        ctx.beginPath();
        bbox.polygon.forEach((pt, i) => {
          const px = pt[0] * (img.naturalWidth * scale) + xOffset;
          const py = pt[1] * (img.naturalHeight * scale) + yOffset;
          if (i === 0) {
            ctx.moveTo(px, py);
          } else {
            ctx.lineTo(px, py);
          }
        });
        ctx.closePath();
        
        ctx.strokeStyle = bbox.is_ai ? 'rgba(239, 68, 68, 0.8)' : 'rgba(168, 85, 247, 0.8)';
        ctx.lineWidth = 2.0 / zoom; // 自适应线宽，防止放大时边线过粗
        ctx.stroke();
        
        ctx.fillStyle = bbox.is_ai ? 'rgba(239, 68, 68, 0.15)' : 'rgba(168, 85, 247, 0.15)';
        ctx.fill();
        
        const labelX = Math.min(...bbox.polygon.map(pt => pt[0] * (img.naturalWidth * scale) + xOffset));
        const labelY = Math.min(...bbox.polygon.map(pt => pt[1] * (img.naturalHeight * scale) + yOffset));
        
        ctx.fillStyle = bbox.is_ai ? '#ef4444' : '#a855f7';
        ctx.font = `bold ${Math.max(10, 12 / zoom)}px sans-serif`; // 标签大小自适应
        ctx.fillText(`${bbox.label} [${idx + 1}]`, labelX + 5, labelY + 16);
      } else {
        // 矩形框
        ctx.strokeStyle = bbox.is_ai ? '#ef4444' : '#6366f1';
        ctx.lineWidth = 2.0 / zoom; // 自适应线宽
        ctx.strokeRect(bx, by, bw, bh);
        
        ctx.fillStyle = bbox.is_ai ? 'rgba(239, 68, 68, 0.1)' : 'rgba(99, 102, 241, 0.1)';
        ctx.fillRect(bx, by, bw, bh);
        
        ctx.fillStyle = bbox.is_ai ? '#ef4444' : '#6366f1';
        ctx.font = `bold ${Math.max(10, 12 / zoom)}px sans-serif`; // 自适应
        ctx.fillText(`${bbox.label} [${idx + 1}]`, bx + 5, by + 16);
      }
    });
    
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
  }, [bboxes, imgLoaded, isDrawing, startPos, currentPos, polygonPoints, taskType, rippleAnimVal]);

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
          is_ai: false
        }]);
        showToast(`成功添加多边形标签：${cleanLabel}`, "success");
      }
      setPolygonPoints([]);
    });
  };

  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z')) {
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
  }, [polygonPoints, bboxes, taskType]);

  // 鼠标滚轮缩放事件处理器 (支持以当前鼠标指针为轴的完美无缝缩放)
  const handleWheel = (e) => {
    if (taskType === 'classification') return;
    e.preventDefault();
    
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;
    
    const zoomFactor = 1.1;
    let newZoom = zoom;
    if (e.deltaY < 0) {
      newZoom = Math.min(newZoom * zoomFactor, 10.0); // 最大放大 10 倍
    } else {
      newZoom = Math.max(newZoom / zoomFactor, 0.5);  // 最小缩小 0.5 倍
    }
    
    if (newZoom === zoom) return;
    
    const cx = canvas.width / 2;
    const cy = canvas.height / 2;
    
    // 滚轮缩放坐标补偿平移偏置算法，保证缩放前后鼠标指针钉在同一个图像空间像素点上
    setPanOffset(prev => ({
      x: mouseX - cx - (mouseX - cx - prev.x) * (newZoom / zoom),
      y: mouseY - cy - (mouseY - cy - prev.y) * (newZoom / zoom)
    }));
    
    setZoom(newZoom);
  };

  // 一键重置视图
  const resetView = () => {
    setZoom(1.0);
    setPanOffset({ x: 0, y: 0 });
    setIsPanning(false);
    showToast("画布缩放与平移视图已成功还原", "info");
  };

  const handleMouseDown = (e) => {
    if (taskType === 'classification') return;
    
    const canvas = canvasRef.current;
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    
    // 鼠标右键按下：进入画布平移拖拽模式 (button === 2)
    if (e.button === 2) {
      setIsPanning(true);
      setLastPanPos({ x, y });
      return;
    }
    
    // 鼠标左键按下：执行描点/框选交互，对物理点击点执行反向逆坐标矩阵变换
    const { x: tx, y: ty } = getUntransformedPos(x, y);
    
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
      setPanOffset(prev => ({ x: prev.x + dx, y: prev.y + dy }));
      setLastPanPos({ x, y });
      return;
    }
    
    // 绘图交互应用逆坐标变换，使其钉在图片原像素坐标上
    const { x: tx, y: ty } = getUntransformedPos(x, y);
    
    if (taskType === 'detection' && isDrawing) {
      setCurrentPos({ x: tx, y: ty });
    } else if (taskType === 'segmentation' && polygonPoints.length > 0) {
      setCurrentPos({ x: tx, y: ty });
    }
  };

  const handleMouseUp = (e) => {
    // 鼠标右键弹起，结束平移拖拽
    if (e.button === 2) {
      setIsPanning(false);
      return;
    }
    
    if (taskType !== 'detection' || !isDrawing) return;
    setIsDrawing(false);
    
    const canvas = canvasRef.current;
    const img = imageRef.current;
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
          is_ai: false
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
          is_ai: true
        })));
        showToast(`AI 辅助推理成功！已绘制 ${res.results.length} 个备选矩形框`, "success");
      }
    } catch (err) {
      showToast(`AI预标注出错: ${err.message}`, "error");
    } finally {
      setAiLoading(false);
    }
  };

  // 保存标注结果
  const handleSave = async () => {
    if (!selectedImage) return;
    
    const annotations = taskType === 'classification' 
      ? [{ label: classLabel }] 
      : bboxes.map(b => ({ 
          label: b.label, 
          box: b.box, 
          polygon: b.polygon || null,
          is_ai: b.is_ai 
        }));
      
    try {
      await apiService.saveAnnotations(selectedImage.id, taskType, annotations);
      showToast("当前图像的标注数据已持久化录入数据库", "success");
      if (onLabelSaved) onLabelSaved();
    } catch (err) {
      showToast(`保存失败: ${err.message}`, "error");
    }
  };

  const handleExport = (format) => {
    try {
      showToast(`正在为您导出并打包成 ${format.toUpperCase()} 格式压缩包...`, "info");
      window.location.href = `/api/export-dataset?format=${format}`;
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
              <span>🖱️ 多边形勾勒：在右侧连续左击连线，按 <b>Enter</b> 闭合，支持 Ctrl+Z 撤销。</span>
              {polygonPoints.length > 0 && (
                <div className="labeler-seg-action-row">
                  <button 
                    type="button"
                    onClick={() => setPolygonPoints(prev => prev.slice(0, -1))}
                    className="btn-secondary labeler-seg-action-btn"
                  >
                    撤销顶点
                  </button>
                  <button 
                    type="button"
                    onClick={() => setPolygonPoints([])}
                    className="btn-secondary labeler-seg-clear-btn"
                  >
                    全部清除
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* 中间 Canvas 标注视口 (已抽取高聚合子组件) */}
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
        // 高性能滚轮缩放与平移状态/事件传递
        zoom={zoom}
        panOffset={panOffset}
        handleWheel={handleWheel}
        resetView={resetView}
      />

      {/* 右侧面板：已存标注与导出 (已抽取高聚合子组件) */}
      <AssetSidebar 
        taskType={taskType}
        classLabel={classLabel}
        bboxes={bboxes}
        setBboxes={setBboxes}
        showToast={showToast}
        handleExport={handleExport}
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

    </div>
  );
}
