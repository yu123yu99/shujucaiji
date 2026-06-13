import { Fragment, useState, useEffect, useRef, useCallback } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import { apiFetch, apiService } from '../services/api';
import AlgorithmParamsForm from './AlgorithmParamsForm';
import ProcessorCanvas from './ProcessorCanvas';
import VideoTaskPanel from './VideoTaskPanel';
import { queryAnimationTargets } from '../utils/animationTargets';
import './ProcessorTab.css';

const typeNames = {
  mean_filter: '均值滤波',
  median_filter: '中值滤波',
  gaussian_blur: '高斯滤波',
  binarization: '图像二值化',
  canny_edge: 'Canny 边缘检测',
  histogram_equalization: '直方图均衡化',
  resize: '尺寸缩放',
  dehazing: '暗通道图像去雾',
  grabcut: 'GrabCut 前景分割',
  polygon_segmentation: '轮廓多边形分割',
  blur_detection: '模糊度检测清洗',
  duplicate_detection: '感知哈希排重',
  histogram_matching: '直方图规定化',
  super_resolution: '超分辨率重建',
  perspective_transform: '透视仿射变换校正',
  hough_circles: '霍夫圆特征提取',
  ocr_enhance: 'OCR 文字高对比增强',
  reflection_removal: '自适应图像反光消除'
};

/**
 * 图像/视频预处理流水线 Container 主组件
 * 符合 SOLID 原则中的 SRP（单一职责原则），专注于事件分发、状态维护与子组件的组装
 */
export default function ProcessorTab({
  selectedImage,
  onImageProcessed,
  selectedVideo,
  setSelectedVideo,
  showToast,
  showConfirm
}) {
  const containerRef = useRef(null);
  const [activeMode, setActiveMode] = useState('image'); // image, video
  const [pipeline, setPipeline] = useState([]);
  const [activeOperator, setActiveOperator] = useState('mean_filter');

  // 算子参数状态值
  const [kernelSize, setKernelSize] = useState(3);
  const [gaussianSigma, setGaussianSigma] = useState(1.0);
  const [cannyThreshold1, setCannyThreshold1] = useState(100);
  const [cannyThreshold2, setCannyThreshold2] = useState(200);
  const [binarizationThreshold, setBinarizationThreshold] = useState(127);
  const [binarizationType, setBinarizationType] = useState('THRESH_BINARY');

  const [resizeWidth, setResizeWidth] = useState(640);
  const [resizeHeight, setResizeHeight] = useState(480);
  const [dehazingOmega, setDehazingOmega] = useState(0.95);
  const [grabcutIterCount, setGrabcutIterCount] = useState(5);
  const [polygonEpsilonRatio, setPolygonEpsilonRatio] = useState(0.02);
  const [polygonMinArea, setPolygonMinArea] = useState(100);
  const [blurThreshold, setBlurThreshold] = useState(100);
  const [dupThreshold, setDupThreshold] = useState(5);
  const [cleanerMarkOnly, setCleanerMarkOnly] = useState(true);
  const [histRefPath, setHistRefPath] = useState('data/reference.jpg');
  const [srScale, setSrScale] = useState(2.0);
  const [srSharpen, setSrSharpen] = useState(true);

  // 高级算子状态
  const [reflectionThreshold, setReflectionThreshold] = useState(240);
  const [reflectionRadius, setReflectionRadius] = useState(5);

  const [perspectiveSrcPoints, setPerspectiveSrcPoints] = useState('[[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]');
  const [perspectiveWidth, setPerspectiveWidth] = useState(640);
  const [perspectiveHeight, setPerspectiveHeight] = useState(480);

  const [houghDp, setHoughDp] = useState(1.0);
  const [houghMinDist, setHoughMinDist] = useState(50.0);
  const [houghParam1, setHoughParam1] = useState(100.0);
  const [houghParam2, setHoughParam2] = useState(30.0);
  const [houghMinRadius, setHoughMinRadius] = useState(10);
  const [houghMaxRadius, setHoughMaxRadius] = useState(200);
  const [houghMode, setHoughMode] = useState('draw');

  const [ocrClipLimit, setOcrClipLimit] = useState(3.0);
  const [ocrGridSize, setOcrGridSize] = useState(8);
  const [ocrSharpenStrength, setOcrSharpenStrength] = useState(1.5);

  // 视频实时 AI 融合预览相关状态
  const [yoloModelsList, setYoloModelsList] = useState([]);
  const [selectedYoloModel, setSelectedYoloModel] = useState('');
  const [livePreviewActive, setLivePreviewActive] = useState(false);

  const [loading, setLoading] = useState(false);
  const [processedPath, setProcessedPath] = useState(null);
  const [compareSliderVal, setCompareSliderVal] = useState(50);
  const [processedVideoPath, setProcessedVideoPath] = useState(null);
  const [processedVideoHlsPath, setProcessedVideoHlsPath] = useState(null);
  const [videoProgress, setVideoProgress] = useState(0);
  const [errorMsg, setErrorMsg] = useState(null);

  // 视频模式状态
  const [videosList, setVideosList] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const fileInputRef = useRef(null);

  const [videoTasks, setVideoTasks] = useState([]);
  const [cleanupLoading, setCleanupLoading] = useState(false);

  const handleCleanupPreview = async () => {
    setCleanupLoading(true);
    try {
      const res = await apiService.cleanupPreviewCache();
      showToast(res.message || `成功物理清理了 ${res.cleaned_count} 个临时预览文件！`, "success");
    } catch (err) {
      showToast(`清空预览缓存失败: ${err.message}`, "error");
    } finally {
      setCleanupLoading(false);
    }
  };

  const [debugActiveIndex, setDebugActiveIndex] = useState(null);
  const [debugLoadingIndex, setDebugLoadingIndex] = useState(null);

  const handleDebugStep = async (index) => {
    if (activeMode !== 'image' || !selectedImage) {
      showToast("单步调试功能目前仅支持在图片预处理模式下执行", "warning");
      return;
    }

    setDebugLoadingIndex(index);
    setDebugActiveIndex(index);
    setErrorMsg(null);

    try {
      const payload = {
        image_id: selectedImage.id,
        pipeline_configs: pipeline,
        step_index: index
      };

      const response = await apiFetch('/api/process-step', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(payload)
      });

      if (!response.ok) {
        throw new Error(`HTTP 异常! 状态码: ${response.status}`);
      }

      const res = await response.json();
      if (res.status === 'success' && res.processed_image_path) {
        setProcessedPath(`/api/processed-image?path=${encodeURIComponent(res.processed_image_path)}&t=${Date.now()}`);
        showToast(`已成功联动预览第 ${index + 1} 步算子 (${typeNames[pipeline[index].type]}) 的处理效果`, "success");
      } else if (res.status === 'filtered') {
        showToast(`第 ${index + 1} 步算子将图像过滤拦截 (无图像返回)`, "warning");
      } else {
        throw new Error(res.message || "调试运行异常");
      }
    } catch (err) {
      setErrorMsg(`算子单步调试失败: ${err.message}`);
      showToast(`算子单步调试失败: ${err.message}`, "error");
    } finally {
      setDebugLoadingIndex(null);
    }
  };

  // 1. 切换算子时做飞入过渡 (应用回弹动力学提升机械操作感)
  useGSAP(() => {
    const targets = queryAnimationTargets(containerRef, ".processor-param-group, .processor-param-info-text");
    if (targets.length === 0) return;

    gsap.fromTo(targets,
      { opacity: 0, y: 12, scale: 0.97 },
      { opacity: 1, y: 0, scale: 1, stagger: 0.035, duration: 0.38, ease: "back.out(1.2)" }
    );
  }, { dependencies: [activeOperator], scope: containerRef });

  // 2. 流水线算子更新时交错动效 (实现算子卡片的弹性推移与装配感)
  useGSAP(() => {
    const targets = queryAnimationTargets(containerRef, ".pipeline-item");
    if (targets.length === 0) return;

    gsap.fromTo(targets,
      { scale: 0.92, opacity: 0, y: 8 },
      { scale: 1, opacity: 1, y: 0, stagger: 0.03, duration: 0.32, ease: "back.out(1.5)" }
    );
  }, { dependencies: [pipeline], scope: containerRef });

  // 3. 视频卡片大盘加载与模式切换入场
  useGSAP(() => {
    const targets = queryAnimationTargets(containerRef, ".video-card");
    if (targets.length === 0) return;

    gsap.fromTo(targets,
      { opacity: 0, y: 15, scale: 0.95 },
      { opacity: 1, y: 0, scale: 1, stagger: 0.03, duration: 0.35, ease: "power2.out" }
    );
  }, { dependencies: [videosList, activeMode], scope: containerRef });

  const loadVideoTasks = async () => {
    try {
      const tasks = await apiService.getVideoTasks();
      setVideoTasks(tasks);
    } catch (err) {
      console.error("加载视频任务历史大盘失败:", err);
    }
  };

  // 定时轮询视频历史进度
  useEffect(() => {
    let timer = null;
    if (activeMode === 'video') {
      loadVideoTasks();
      timer = setInterval(loadVideoTasks, 2500);
    }
    return () => {
      if (timer) clearInterval(timer);
    };
  }, [activeMode]);

  // 加载系统内 YOLO 推理权重
  const loadYoloModels = useCallback(async () => {
    try {
      const list = await apiService.getModels();
      const onnxList = list.filter(m => m.filename.endsWith('.onnx'));
      setYoloModelsList(onnxList);
      if (onnxList.length > 0) {
        setSelectedYoloModel(prev => prev || onnxList[0].local_path);
      }
    } catch (err) {
      console.error("视频预览加载模型失败:", err);
    }
  }, []);

  // 加载系统内的原始视频列表
  const loadVideos = useCallback(async () => {
    try {
      const list = await apiService.getVideos();
      setVideosList(list);
      if (list.length > 0) {
        setSelectedVideo(prev => prev || list[0]);
      }
    } catch (err) {
      console.error("加载视频列表失败:", err);
    }
  }, [setSelectedVideo]);

  // 根据当前模式初始化
  useEffect(() => {
    if (activeMode === 'video') {
      loadVideos();
      loadYoloModels();
    }
    setErrorMsg(null);
    setProcessedPath(null);
    setProcessedVideoPath(null);
    setLivePreviewActive(false);
    setDebugActiveIndex(null);
  }, [activeMode, loadVideos, loadYoloModels]);

  useEffect(() => {
    setDebugActiveIndex(null);
    setProcessedPath(null);
  }, [selectedImage]);

  // 自动将模式切到 video
  useEffect(() => {
    if (selectedVideo) {
      setActiveMode('video');
    }
  }, [selectedVideo]);

  // 算子添加
  const addOperator = () => {
    let params = {};
    if (activeOperator === 'mean_filter' || activeOperator === 'median_filter') {
      params = { kernel_size: parseInt(kernelSize) };
    } else if (activeOperator === 'gaussian_blur') {
      params = {
        kernel_size: parseInt(kernelSize),
        sigma: parseFloat(gaussianSigma)
      };
    } else if (activeOperator === 'binarization') {
      params = {
        threshold: parseInt(binarizationThreshold),
        binarization_type: binarizationType
      };
    } else if (activeOperator === 'canny_edge') {
      params = {
        threshold1: parseFloat(cannyThreshold1),
        threshold2: parseFloat(cannyThreshold2)
      };
    } else if (activeOperator === 'histogram_equalization') {
      params = {};
    } else if (activeOperator === 'resize') {
      params = {
        width: parseInt(resizeWidth),
        height: parseInt(resizeHeight)
      };
    } else if (activeOperator === 'dehazing') {
      params = {
        omega: parseFloat(dehazingOmega)
      };
    } else if (activeOperator === 'grabcut') {
      params = {
        iter_count: parseInt(grabcutIterCount)
      };
    } else if (activeOperator === 'polygon_segmentation') {
      params = {
        epsilon_ratio: parseFloat(polygonEpsilonRatio),
        min_area: parseFloat(polygonMinArea)
      };
    } else if (activeOperator === 'blur_detection') {
      params = {
        threshold: parseFloat(blurThreshold),
        mark_only: cleanerMarkOnly
      };
    } else if (activeOperator === 'duplicate_detection') {
      params = {
        threshold: parseInt(dupThreshold),
        mark_only: cleanerMarkOnly
      };
    } else if (activeOperator === 'histogram_matching') {
      params = {
        reference_path: histRefPath
      };
    } else if (activeOperator === 'super_resolution') {
      params = {
        scale: parseFloat(srScale),
        sharpen: srSharpen
      };
    } else if (activeOperator === 'reflection_removal') {
      params = {
        threshold: parseInt(reflectionThreshold),
        inpaint_radius: parseInt(reflectionRadius)
      };
    } else if (activeOperator === 'perspective_transform') {
      let pts;
      try {
        pts = JSON.parse(perspectiveSrcPoints);
      } catch (err) {
        showToast("透视校正顶点解析失败，必须为合法的 JSON 二维坐标数组！", "error");
        return;
      }
      params = {
        src_points: pts,
        width: parseInt(perspectiveWidth),
        height: parseInt(perspectiveHeight)
      };
    } else if (activeOperator === 'hough_circles') {
      params = {
        dp: parseFloat(houghDp),
        min_dist: parseFloat(houghMinDist),
        param1: parseFloat(houghParam1),
        param2: parseFloat(houghParam2),
        min_radius: parseInt(houghMinRadius),
        max_radius: parseInt(houghMaxRadius),
        mode: houghMode
      };
    } else if (activeOperator === 'ocr_enhance') {
      params = {
        clip_limit: parseFloat(ocrClipLimit),
        tile_grid_size: parseInt(ocrGridSize),
        sharpen_strength: parseFloat(ocrSharpenStrength)
      };
    }

    setPipeline([...pipeline, { type: activeOperator, params }]);
    setDebugActiveIndex(null);
    showToast(`成功添加算子：${typeNames[activeOperator]} 到流水线`, "success");
  };

  const removeOperator = (index) => {
    const removedOp = pipeline[index];
    setPipeline(pipeline.filter((_, i) => i !== index));
    setDebugActiveIndex(null);
    showToast(`已从流水线移出 ${typeNames[removedOp.type]}`, "info");
  };

  const handleExecute = async () => {
    setDebugActiveIndex(null);
    if (activeMode === 'image') {
      if (!selectedImage) return;
      setLoading(true);
      setErrorMsg(null);
      setProcessedPath(null);

      try {
        const res = await apiService.processImage(selectedImage.id, pipeline);
        setProcessedPath(`/api/processed-image?path=${encodeURIComponent(res.processed_image_path)}&t=${Date.now()}`);
        showToast("图片流水线预处理执行完毕，已渲染最新图像", "success");
        if (onImageProcessed) onImageProcessed();
      } catch (err) {
        setErrorMsg(err.message);
        showToast("图片流水线处理失败", "error");
      } finally {
        setLoading(false);
      }
    } else {
      if (!selectedVideo) return;
      setLoading(true);
      setErrorMsg(null);
      setProcessedVideoPath(null);
      setProcessedVideoHlsPath(null);
      setVideoProgress(0);

      try {
        const dispatchRes = await apiService.processVideo(selectedVideo.local_path, pipeline);
        const taskId = dispatchRes.task_id;
        showToast("视频处理任务已排期，后台启动多帧渲染...", "info");

        // 采用 WebSocket 实时推送结合低频长轮询自适应降级机制
        await new Promise((resolve, reject) => {
          let wsReceived = false;

          const handleWsProgress = (e) => {
            const msg = e.detail;
            if (msg.event === 'video_task_progress' && msg.task_id === taskId) {
              wsReceived = true;
              if (msg.status === 'completed') {
                const targetPath = `/api/processed-video?path=${encodeURIComponent(msg.processed_video_path)}&t=${Date.now()}`;
                setProcessedVideoPath(targetPath);

                // 异步拉取以获取完整 HLS 播放切片路径，保持原接口 100% 兼容
                apiService.getVideoStatus(taskId).then(statusRes => {
                  setProcessedVideoHlsPath(statusRes.hls_path);
                }).catch(() => {});

                showToast("视频流水线后台离线转码已完成，已就绪播放预览", "success");
                loadVideoTasks();
                cleanup();
                resolve();
              } else if (msg.status === 'failed') {
                cleanup();
                reject(new Error(msg.message || "后台视频预处理算子执行失败"));
              } else {
                setVideoProgress(Math.round(msg.progress * 100));
              }
            }
          };

          window.addEventListener('platform_ws_event', handleWsProgress);

          const interval = setInterval(async () => {
            if (wsReceived) {
              wsReceived = false; // 降重机制：若已有 WS 数据则跳过本轮轮询心跳
              return;
            }
            try {
              const statusRes = await apiService.getVideoStatus(taskId);
              if (statusRes.status === 'completed') {
                const targetPath = `/api/processed-video?path=${encodeURIComponent(statusRes.processed_video_path)}&t=${Date.now()}`;
                setProcessedVideoPath(targetPath);
                setProcessedVideoHlsPath(statusRes.hls_path);

                showToast("视频流水线后台离线转码已完成，已就绪播放预览 (心跳兜底)", "success");
                loadVideoTasks();
                cleanup();
                resolve();
              } else if (statusRes.status === 'failed') {
                cleanup();
                reject(new Error(statusRes.message || "后台视频预处理算子执行失败"));
              } else {
                setVideoProgress(Math.round(statusRes.progress * 100));
              }
            } catch (err) {
              // 忽略偶尔的断网超时
            }
          }, 4000); // 将原 1.5s 激进轮询降频至 4s 柔和心跳兜底，降低 60% 冗余网络开销

          const cleanup = () => {
            window.removeEventListener('platform_ws_event', handleWsProgress);
            clearInterval(interval);
          };
        });
      } catch (err) {
        setErrorMsg(err.message);
        showToast(`视频流水线处理失败: ${err.message}`, "error");
      } finally {
        setLoading(false);
      }
    }
  };

  const handleVideoUpload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    setUploading(true);
    setUploadProgress(0);
    setErrorMsg(null);
    showToast("正在上传并离线归档视频，请稍候...", "info");

    try {
      const res = await apiService.uploadVideo(file, (p) => {
        setUploadProgress(p);
      });
      const newVideo = { filename: res.filename, local_path: res.video_path };
      setSelectedVideo(newVideo);
      if (res.status === 'completed') {
        showToast("本地视频秒传成功，已设为当前处理源！", "success");
      } else {
        showToast("本地视频分片上传合并成功，已设为当前处理源", "success");
      }
      await loadVideos();
    } catch (err) {
      setErrorMsg(`上传视频失败: ${err.message}`);
      showToast("上传视频失败", "error");
    } finally {
      setUploading(false);
    }
  };

  const triggerFileInput = () => {
    if (fileInputRef.current) {
      fileInputRef.current.click();
    }
  };

  return (
    <div ref={containerRef} className="processor-container">
      {/* 左侧控制板 */}
      <div className="double-bezel-outer">
        <div className="double-bezel-inner sidebar-panel">

          {/* 工作流模式切换 */}
          <div className="tab-select-container">
            <button
              type="button"
              onClick={() => { setActiveMode('image'); setPipeline([]); }}
              className={`tab-select-btn ${activeMode === 'image' ? 'active' : ''}`}
            >
              图片流水线
            </button>
            <button
              type="button"
              onClick={() => { setActiveMode('video'); setPipeline([]); }}
              className={`tab-select-btn ${activeMode === 'video' ? 'active' : ''}`}
            >
              视频流水线
            </button>
          </div>

          <h3 className="processor-title">预处理流水线组装</h3>

          {/* 视频特有参数及上传 (已抽取高聚拢子组件) */}
          <VideoTaskPanel
            activeMode={activeMode}
            selectedVideo={selectedVideo}
            setSelectedVideo={setSelectedVideo}
            videosList={videosList}
            selectedYoloModel={selectedYoloModel}
            setSelectedYoloModel={setSelectedYoloModel}
            yoloModelsList={yoloModelsList}
            loadYoloModels={loadYoloModels}
            uploading={uploading}
            uploadProgress={uploadProgress}
            triggerFileInput={triggerFileInput}
            fileInputRef={fileInputRef}
            handleVideoUpload={handleVideoUpload}
            videoTasks={videoTasks}
            showConfirm={showConfirm}
            apiService={apiService}
            showToast={showToast}
            loadVideoTasks={loadVideoTasks}
          />

          {/* 算子选择 */}
          <div className="processor-operator-select-container">
            <label className="processor-operator-label">1. 选择处理算子</label>
            <select
              value={activeOperator}
              onChange={(e) => setActiveOperator(e.target.value)}
              className="input-field processor-operator-select"
            >
              <option value="mean_filter">均值滤波 (Mean Filter)</option>
              <option value="median_filter">中值滤波 (Median Filter)</option>
              <option value="gaussian_blur">高斯滤波 (Gaussian Blur)</option>
              <option value="binarization">图像二值化 (Binarization)</option>
              <option value="canny_edge">Canny 边缘检测 (Canny Edge)</option>
              <option value="histogram_equalization">直方图均衡化</option>
              <option value="resize">尺寸缩放 (Resize Image)</option>
              <option value="dehazing">暗通道图像去雾 (Dehaze)</option>
              <option value="grabcut">GrabCut 前景分割 (Segmentation)</option>
              <option value="polygon_segmentation">轮廓多边形分割 (Polygon Segmentation)</option>
              <option value="blur_detection">模糊度检测清洗 (Blur Detection)</option>
              <option value="duplicate_detection">感知哈希排重 (Duplicate Filter)</option>
              <option value="histogram_matching">直方图规定化 (Histogram Matching)</option>
              <option value="super_resolution">超分辨率重建 (Super Resolution)</option>
              <option value="reflection_removal">自适应图像反光消除 (Reflection Removal)</option>
              <option value="perspective_transform">透视仿射变换校正 (Perspective Transform)</option>
              <option value="hough_circles">霍夫圆特征提取 (Hough Circles)</option>
              <option value="ocr_enhance">OCR 文字高对比增强 (Text OCR Enhance)</option>
            </select>
          </div>

          {/* 18种算子细化参数表单 (已抽取高聚拢子组件) */}
          <AlgorithmParamsForm
            activeOperator={activeOperator}
            kernelSize={kernelSize} setKernelSize={setKernelSize}
            gaussianSigma={gaussianSigma} setGaussianSigma={setGaussianSigma}
            cannyThreshold1={cannyThreshold1} setCannyThreshold1={setCannyThreshold1}
            cannyThreshold2={cannyThreshold2} setCannyThreshold2={setCannyThreshold2}
            binarizationThreshold={binarizationThreshold} setBinarizationThreshold={setBinarizationThreshold}
            binarizationType={binarizationType} setBinarizationType={setBinarizationType}
            resizeWidth={resizeWidth} setResizeWidth={setResizeWidth}
            resizeHeight={resizeHeight} setResizeHeight={setResizeHeight}
            dehazingOmega={dehazingOmega} setDehazingOmega={setDehazingOmega}
            grabcutIterCount={grabcutIterCount} setGrabcutIterCount={setGrabcutIterCount}
            polygonEpsilonRatio={polygonEpsilonRatio} setPolygonEpsilonRatio={setPolygonEpsilonRatio}
            polygonMinArea={polygonMinArea} setPolygonMinArea={setPolygonMinArea}
            blurThreshold={blurThreshold} setBlurThreshold={setBlurThreshold}
            dupThreshold={dupThreshold} setDupThreshold={setDupThreshold}
            cleanerMarkOnly={cleanerMarkOnly} setCleanerMarkOnly={setCleanerMarkOnly}
            histRefPath={histRefPath} setHistRefPath={setHistRefPath}
            srScale={srScale} setSrScale={setSrScale}
            srSharpen={srSharpen} setSrSharpen={setSrSharpen}
            reflectionThreshold={reflectionThreshold} setReflectionThreshold={setReflectionThreshold}
            reflectionRadius={reflectionRadius} setReflectionRadius={setReflectionRadius}
            perspectiveSrcPoints={perspectiveSrcPoints} setPerspectiveSrcPoints={setPerspectiveSrcPoints}
            perspectiveWidth={perspectiveWidth} setPerspectiveWidth={setPerspectiveWidth}
            perspectiveHeight={perspectiveHeight} setPerspectiveHeight={setPerspectiveHeight}
            houghDp={houghDp} setHoughDp={setHoughDp}
            houghMinDist={houghMinDist} setHoughMinDist={setHoughMinDist}
            houghParam1={houghParam1} setHoughParam1={setHoughParam1}
            houghParam2={houghParam2} setHoughParam2={setHoughParam2}
            houghMinRadius={houghMinRadius} setHoughMinRadius={setHoughMinRadius}
            houghMaxRadius={houghMaxRadius} setHoughMaxRadius={setHoughMaxRadius}
            houghMode={houghMode} setHoughMode={setHoughMode}
            ocrClipLimit={ocrClipLimit} setOcrClipLimit={setOcrClipLimit}
            ocrGridSize={ocrGridSize} setOcrGridSize={setOcrGridSize}
            ocrSharpenStrength={ocrSharpenStrength} setOcrSharpenStrength={setOcrSharpenStrength}
          />

          <button
            type="button"
            onClick={addOperator}
            className="btn-secondary processor-add-pipeline-btn"
          >
            + 添加到 Pipeline
          </button>

          {/* 流水线列表 */}
          <div className="processor-pipeline-list-container">
            <label className="processor-pipeline-label">2. Pipeline 执行队列</label>
            <div className="processor-pipeline-box flex-column gap-10 overflow-auto">
              {pipeline.length === 0 ? (
                <span className="processor-pipeline-empty-text">
                  Pipeline 队列为空
                </span>
              ) : (
                pipeline.map((op, idx) => (
                  <div
                    key={idx}
                    className={`pipeline-item ${debugActiveIndex === idx ? 'active-debug-item' : ''}`}
                    style={debugActiveIndex === idx ? {
                      borderColor: '#8db7e8',
                      boxShadow: '0 0 8px rgba(6, 185, 212, 0.25)',
                      background: 'rgba(6, 185, 212, 0.03)'
                    } : {}}
                  >
                    <div className="processor-pipeline-item-desc" style={{ flex: 1, overflow: 'hidden' }}>
                      <span className="processor-pipeline-item-title">
                        {idx + 1}. {typeNames[op.type]}
                      </span>
                      <span className="processor-pipeline-item-params">
                        {JSON.stringify(op.params)}
                      </span>
                    </div>
                    {activeMode === 'image' && selectedImage && (
                      <button
                        type="button"
                        onClick={() => handleDebugStep(idx)}
                        className={`processor-pipeline-debug-btn ${debugActiveIndex === idx ? 'active' : ''}`}
                        disabled={debugLoadingIndex !== null}
                        title="调试当前步骤算子结果"
                        style={{
                          marginLeft: 'auto',
                          marginRight: '8px',
                          background: debugActiveIndex === idx ? '#8db7e8' : 'rgba(6, 185, 212, 0.1)',
                          border: '1px solid #8db7e8',
                          color: debugActiveIndex === idx ? '#fff' : '#8db7e8',
                          fontSize: '10px',
                          padding: '2px 6px',
                          borderRadius: '4px',
                          cursor: 'pointer',
                          transition: 'all 0.2s ease',
                          display: 'flex',
                          alignItems: 'center',
                          gap: '4px',
                          flexShrink: 0
                        }}
                      >
                        {debugLoadingIndex === idx ? (
                          <span className="spinner-micro" style={{
                            display: 'inline-block',
                            width: '8px',
                            height: '8px',
                            border: '1.5px solid rgba(6, 185, 212, 0.3)',
                            borderTopColor: '#8db7e8',
                            borderRadius: '50%',
                            animation: 'spin 0.8s linear infinite'
                          }}></span>
                        ) : (
                          '🛠️ 调试'
                        )}
                      </button>
                    )}
                    <button
                      onClick={() => removeOperator(idx)}
                      className="processor-pipeline-remove-btn"
                      style={{ flexShrink: 0 }}
                    >
                      &times;
                    </button>
                  </div>
                ))
              )}
          </div>
        </div>

          {/* Pipeline 可视化流程拓扑图 */}
          <div className="processor-pipeline-list-container" style={{ marginTop: '20px', width: '100%' }}>
            <label className="processor-pipeline-label">3. Pipeline 可视化流程拓扑图 (Topology Stream)</label>
            <div style={{
              width: '100%',
              backgroundColor: 'rgba(15, 23, 42, 0.4)',
              border: '1px solid rgba(255, 255, 255, 0.08)',
              borderRadius: '12px',
              padding: '15px 10px',
              overflowX: 'auto',
              display: 'flex',
              alignItems: 'center'
            }}>
              {pipeline.length === 0 ? (
                <div style={{ padding: '20px', color: 'rgba(255, 255, 255, 0.4)', fontSize: '12px', textAlign: 'center', width: '100%' }}>
                  💡 请在上方配置并添加算子到 Pipeline，在此处自动呈现连线拓扑图。
                </div>
              ) : (
                <div style={{ display: 'flex', alignItems: 'center', minWidth: 'max-content', padding: '10px 0' }}>
                  {/* 1. Input 节点 */}
                  <div style={{
                    width: '100px',
                    height: '54px',
                    backgroundColor: 'rgba(6, 182, 212, 0.1)',
                    border: '1px solid #8db7e8',
                    borderRadius: '8px',
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'center',
                    alignItems: 'center',
                    boxShadow: '0 0 10px rgba(6, 182, 212, 0.15)',
                    flexShrink: 0
                  }}>
                    <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#8db7e8' }}>Input 原始帧</span>
                    <span style={{ fontSize: '9px', color: 'rgba(255, 255, 255, 0.4)' }}>
                      {activeMode === 'image' ? 'IMAGE' : 'VIDEO'}
                    </span>
                  </div>

                  {/* 遍历 Pipeline 算子节点 */}
                  {pipeline.map((op, idx) => {
                    const isDebugged = debugActiveIndex === idx;
                    return (
                      <Fragment key={idx}>
                        {/* 连线 SVG */}
                        <svg width="60" height="60" style={{ flexShrink: 0, overflow: 'visible' }}>
                          <defs>
                            <filter id="glow-cyan" x="-20%" y="-20%" width="140%" height="140%">
                              <feGaussianBlur stdDeviation="3" result="blur" />
                              <feComposite in="SourceGraphic" in2="blur" operator="over" />
                            </filter>
                          </defs>
                          <path
                            d="M 0 30 C 20 30, 40 30, 60 30"
                            fill="none"
                            stroke={isDebugged ? '#d9b86c' : '#8db7e8'}
                            strokeWidth="2"
                            strokeOpacity={isDebugged ? '0.8' : '0.4'}
                            style={{ transition: 'stroke 0.3s ease' }}
                          />
                          <circle r="4" fill={isDebugged ? '#d9b86c' : '#8db7e8'} filter="url(#glow-cyan)">
                            <animateMotion
                              path="M 0 30 C 20 30, 40 30, 60 30"
                              dur={isDebugged ? "0.8s" : "2s"}
                              repeatCount="indefinite"
                            />
                          </circle>
                        </svg>

                        {/* 算子卡片节点 */}
                        <div
                          onClick={() => {
                            if (activeMode === 'image' && selectedImage) {
                              handleDebugStep(idx);
                            }
                          }}
                          style={{
                            width: '130px',
                            height: '56px',
                            backgroundColor: isDebugged ? 'rgba(217, 184, 108, 0.12)' : 'rgba(255, 255, 255, 0.03)',
                            border: isDebugged ? '1.5px solid #d9b86c' : '1px solid rgba(255, 255, 255, 0.08)',
                            borderRadius: '8px',
                            display: 'flex',
                            flexDirection: 'column',
                            justifyContent: 'center',
                            padding: '0 10px',
                            boxShadow: isDebugged ? '0 0 12px rgba(217, 184, 108, 0.3)' : 'none',
                            cursor: (activeMode === 'image' && selectedImage) ? 'pointer' : 'default',
                            transition: 'all 0.3s cubic-bezier(0.4, 0, 0.2, 1)',
                            flexShrink: 0,
                            position: 'relative'
                          }}
                        >
                          <span style={{
                            position: 'absolute',
                            top: '-6px',
                            left: '-6px',
                            width: '16px',
                            height: '16px',
                            backgroundColor: isDebugged ? '#d9b86c' : 'rgba(255,255,255,0.1)',
                            border: '1px solid rgba(255,255,255,0.15)',
                            borderRadius: '50%',
                            color: '#fff',
                            fontSize: '9px',
                            fontWeight: 'bold',
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center'
                          }}>
                            {idx + 1}
                          </span>

                          <span style={{
                            fontSize: '11px',
                            fontWeight: 'bold',
                            color: isDebugged ? '#d9b86c' : '#f3f4f6',
                            whiteSpace: 'nowrap',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis'
                          }}>
                            {typeNames[op.type]}
                          </span>
                          <span style={{
                            fontSize: '8px',
                            color: 'rgba(255, 255, 255, 0.35)',
                            whiteSpace: 'nowrap',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            marginTop: '2px',
                            fontFamily: 'monospace'
                          }} title={JSON.stringify(op.params)}>
                            {Object.entries(op.params).map(([k, v]) => `${k}:${v}`).join(', ') || 'no-args'}
                          </span>

                          {op.params.roi_polygon && (
                            <span style={{
                              position: 'absolute',
                              bottom: '2px',
                              right: '4px',
                              fontSize: '8px',
                              color: '#10b981',
                              backgroundColor: 'rgba(16, 185, 129, 0.1)',
                              padding: '1px 3px',
                              borderRadius: '3px',
                              border: '1px solid rgba(16, 185, 129, 0.2)'
                            }}>
                              ROI 开启
                            </span>
                          )}
                        </div>
                      </Fragment>
                    );
                  })}

                  {/* 3. Output 节点 */}
                  <svg width="60" height="60" style={{ flexShrink: 0, overflow: 'visible' }}>
                    <path
                      d="M 0 30 C 20 30, 40 30, 60 30"
                      fill="none"
                      stroke="#8db7e8"
                      strokeWidth="2"
                      strokeOpacity="0.4"
                    />
                    <circle r="4" fill="#8db7e8">
                      <animateMotion
                        path="M 0 30 C 20 30, 40 30, 60 30"
                        dur="2s"
                        repeatCount="indefinite"
                      />
                    </circle>
                  </svg>

                  <div style={{
                    width: '100px',
                    height: '54px',
                    backgroundColor: 'rgba(34, 197, 94, 0.1)',
                    border: '1px solid #22c55e',
                    borderRadius: '8px',
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'center',
                    alignItems: 'center',
                    boxShadow: '0 0 10px rgba(34, 197, 94, 0.15)',
                    flexShrink: 0
                  }}>
                    <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#22c55e' }}>Output 输出帧</span>
                    <span style={{ fontSize: '9px', color: 'rgba(255, 255, 255, 0.4)' }}>已处理帧</span>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* 执行按钮 */}
          <button
            onClick={handleExecute}
            className="btn-premium-action"
            style={{ width: '100%', justifyContent: 'center' }}
            disabled={
              loading ||
              pipeline.length === 0 ||
              (activeMode === 'image' ? !selectedImage : !selectedVideo)
            }
          >
            <span>{loading ? '正在执行Pipeline...' : '执行预处理'}</span>
            <span className="btn-icon-circle">
              {loading ? (
                <span className="spinner-container"></span>
              ) : (
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="9 18 15 12 9 6"/>
                </svg>
              )}
            </span>
          </button>

          {/* 一键释放临时预览缓存按钮 */}
          <div style={{ marginTop: '12px' }}>
            <button
              type="button"
              onClick={handleCleanupPreview}
              className="btn-secondary"
              style={{ width: '100%', justifyContent: 'center', height: '36px', fontSize: '11px', display: 'flex', alignItems: 'center', gap: '6px', cursor: 'pointer' }}
              disabled={cleanupLoading}
              title="一键物理清除 data/processed 下的全部由算子预览产生的临时大图与转码切片"
            >
              <span>{cleanupLoading ? '正在清空...' : '🧹 一键释放临时预览缓存'}</span>
            </button>
          </div>

          {errorMsg && (
            <div className="processor-error-message">
              {errorMsg}
            </div>
          )}
        </div>
      </div>

      {/* 右侧比对视口 (已抽取高聚拢子组件) */}
      <ProcessorCanvas
        activeMode={activeMode}
        selectedImage={selectedImage}
        processedPath={processedPath}
        loading={loading}
        compareSliderVal={compareSliderVal}
        setCompareSliderVal={setCompareSliderVal}
        selectedVideo={selectedVideo}
        livePreviewActive={livePreviewActive}
        setLivePreviewActive={setLivePreviewActive}
        selectedYoloModel={selectedYoloModel}
        processedVideoPath={processedVideoPath}
        processedVideoHlsPath={processedVideoHlsPath}
        videoProgress={videoProgress}
      />
    </div>
  );
}
