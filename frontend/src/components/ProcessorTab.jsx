import React, { useState, useEffect, useRef } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import { apiService } from '../services/api';
import AlgorithmParamsForm from './AlgorithmParamsForm';
import ProcessorCanvas from './ProcessorCanvas';
import VideoTaskPanel from './VideoTaskPanel';
import '../App.css';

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
  showAlert,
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
  const [errorMsg, setErrorMsg] = useState(null);

  // 视频模式状态
  const [videosList, setVideosList] = useState([]);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef(null);
  
  const [videoTasks, setVideoTasks] = useState([]);

  // 1. 切换算子时做飞入过渡
  useGSAP(() => {
    gsap.from(".processor-param-group, .processor-param-info-text", {
      opacity: 0,
      y: 10,
      stagger: 0.05,
      duration: 0.35,
      ease: "power2.out"
    });
  }, { dependencies: [activeOperator], scope: containerRef });

  // 2. 流水线算子更新时交错动效
  useGSAP(() => {
    gsap.from(".pipeline-item", {
      scale: 0.9,
      opacity: 0,
      y: 5,
      stagger: 0.05,
      duration: 0.3,
      ease: "power2.out"
    });
  }, { dependencies: [pipeline], scope: containerRef });

  // 3. 视频卡片大盘加载与模式切换入场
  useGSAP(() => {
    gsap.fromTo(".video-card",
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
  const loadYoloModels = async () => {
    try {
      const list = await apiService.getModels();
      const onnxList = list.filter(m => m.filename.endsWith('.onnx'));
      setYoloModelsList(onnxList);
      if (onnxList.length > 0 && !selectedYoloModel) {
        setSelectedYoloModel(onnxList[0].local_path);
      }
    } catch (err) {
      console.error("视频预览加载模型失败:", err);
    }
  };

  // 加载系统内的原始视频列表
  const loadVideos = async () => {
    try {
      const list = await apiService.getVideos();
      setVideosList(list);
      if (!selectedVideo && list.length > 0) {
        setSelectedVideo(list[0]);
      }
    } catch (err) {
      console.error("加载视频列表失败:", err);
    }
  };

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
  }, [activeMode]);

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
      let pts = null;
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
    showToast(`成功添加算子：${typeNames[activeOperator]} 到流水线`, "success");
  };

  const removeOperator = (index) => {
    const removedOp = pipeline[index];
    setPipeline(pipeline.filter((_, i) => i !== index));
    showToast(`已从流水线移出 ${typeNames[removedOp.type]}`, "info");
  };

  const handleExecute = async () => {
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

      try {
        const res = await apiService.processVideo(selectedVideo.local_path, pipeline);
        setProcessedVideoPath(`/api/processed-video?path=${encodeURIComponent(res.processed_video_path)}&t=${Date.now()}`);
        showToast("视频流水线后台离线转码已完成，可点击播放预览", "success");
      } catch (err) {
        setErrorMsg(err.message);
        showToast("视频流水线处理失败", "error");
      } finally {
        setLoading(false);
      }
    }
  };

  const handleVideoUpload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    setUploading(true);
    setErrorMsg(null);
    showToast("正在上传并离线归档视频，请稍候...", "info");

    try {
      const res = await apiService.uploadVideo(file);
      const newVideo = { filename: res.filename, local_path: res.video_path };
      setSelectedVideo(newVideo);
      showToast("本地视频上传成功并已设为当前处理源", "success");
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
                  <div key={idx} className="pipeline-item">
                    <div className="processor-pipeline-item-desc">
                      <span className="processor-pipeline-item-title">
                        {idx + 1}. {typeNames[op.type]}
                      </span>
                      <span className="processor-pipeline-item-params">
                        {JSON.stringify(op.params)}
                      </span>
                    </div>
                    <button 
                      onClick={() => removeOperator(idx)}
                      className="processor-pipeline-remove-btn"
                    >
                      &times;
                    </button>
                  </div>
                ))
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
        setSelectedYoloModel={setSelectedYoloModel}
        processedVideoPath={processedVideoPath}
      />
    </div>
  );
}
