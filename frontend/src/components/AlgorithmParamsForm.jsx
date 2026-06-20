import { useRef, useEffect } from 'react';
import { gsap } from 'gsap';

/**
 * 图像/视频处理 Pipeline 算子参数表单配置组件
 * 符合 SOLID 单一职责原则 (SRP)，将繁杂 of 18 种图像处理器算法表单独立封装，提升代码整洁度与模块化水准
 */
export default function AlgorithmParamsForm({
  activeOperator,
  kernelSize, setKernelSize,
  gaussianSigma, setGaussianSigma,
  cannyThreshold1, setCannyThreshold1,
  cannyThreshold2, setCannyThreshold2,
  binarizationThreshold, setBinarizationThreshold,
  binarizationType, setBinarizationType,
  resizeWidth, setResizeWidth,
  resizeHeight, setResizeHeight,
  dehazingOmega, setDehazingOmega,
  grabcutIterCount, setGrabcutIterCount,
  polygonEpsilonRatio, setPolygonEpsilonRatio,
  polygonMinArea, setPolygonMinArea,
  blurThreshold, setBlurThreshold,
  dupThreshold, setDupThreshold,
  cleanerMarkOnly, setCleanerMarkOnly,
  histRefPath, setHistRefPath,
  srScale, setSrScale,
  srSharpen, setSrSharpen,
  reflectionThreshold, setReflectionThreshold,
  reflectionRadius, setReflectionRadius,
  perspectiveSrcPoints, setPerspectiveSrcPoints,
  perspectiveWidth, setPerspectiveWidth,
  perspectiveHeight, setPerspectiveHeight,
  houghDp, setHoughDp,
  houghMinDist, setHoughMinDist,
  houghParam2, setHoughParam2,
  houghMinRadius, setHoughMinRadius,
  houghMaxRadius, setHoughMaxRadius,
  houghMode, setHoughMode,
  ocrClipLimit, setOcrClipLimit,
  ocrGridSize, setOcrGridSize,
  ocrSharpenStrength, setOcrSharpenStrength,
  nodeId, setNodeId,
  nodeDependencies, setNodeDependencies
}) {
  const containerRef = useRef(null);

  useEffect(() => {
    if (containerRef.current) {
      const targets = containerRef.current.querySelectorAll('.processor-param-group, .processor-param-info-text');
      if (targets.length > 0) {
        gsap.fromTo(targets,
          { height: 0, opacity: 0, transformOrigin: 'top', scaleY: 0.8 },
          { height: 'auto', opacity: 1, scaleY: 1, duration: 0.4, ease: 'power3.inOut', stagger: 0.04 }
        );
      }
    }
  }, [activeOperator]);

  return (
    <div ref={containerRef} className="processor-param-panel">
      <span className="processor-param-title">参数设置</span>

      {(activeOperator === 'mean_filter' || activeOperator === 'median_filter' || activeOperator === 'gaussian_blur') && (
        <div className="processor-param-group">
          <label className="processor-label-text">核大小 (Kernel Size: {kernelSize}x{kernelSize})</label>
          <input
            type="range"
            min="3"
            max="15"
            step="2"
            value={kernelSize}
            onChange={(e) => setKernelSize(e.target.value)}
            className="processor-param-slider"
          />
        </div>
      )}

      {activeOperator === 'gaussian_blur' && (
        <div className="processor-param-group">
          <label className="processor-label-text">标准差 (Sigma: {gaussianSigma})</label>
          <input
            type="range"
            min="0.1"
            max="5.0"
            step="0.1"
            value={gaussianSigma}
            onChange={(e) => setGaussianSigma(e.target.value)}
            className="processor-param-slider"
          />
        </div>
      )}

      {activeOperator === 'binarization' && (
        <>
          <div className="processor-param-group">
            <label className="processor-label-text">二值化阈值: {binarizationThreshold}</label>
            <input
              type="range"
              min="0"
              max="255"
              value={binarizationThreshold}
              onChange={(e) => setBinarizationThreshold(e.target.value)}
              className="processor-param-slider"
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">二值化类型</label>
            <select
              value={binarizationType}
              onChange={(e) => setBinarizationType(e.target.value)}
              className="input-field processor-select-field"
            >
              <option value="THRESH_BINARY">常规二值化</option>
              <option value="THRESH_BINARY_INV">反色二值化</option>
              <option value="THRESH_OTSU">大津算法 (自动计算阈值)</option>
            </select>
          </div>
        </>
      )}

      {activeOperator === 'canny_edge' && (
        <>
          <div className="processor-param-group">
            <label className="processor-label-text">低阈值 (Threshold 1: {cannyThreshold1})</label>
            <input
              type="range"
              min="0"
              max="255"
              value={cannyThreshold1}
              onChange={(e) => setCannyThreshold1(e.target.value)}
              className="processor-param-slider"
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">高阈值 (Threshold 2: {cannyThreshold2})</label>
            <input
              type="range"
              min="0"
              max="255"
              value={cannyThreshold2}
              onChange={(e) => setCannyThreshold2(e.target.value)}
              className="processor-param-slider"
            />
          </div>
        </>
      )}

      {activeOperator === 'histogram_equalization' && (
        <span className="processor-param-info-text">
          💡 彩色图像将自动在 YCrCb 空间进行亮度通道均衡化，保留原色彩。
        </span>
      )}

      {activeOperator === 'resize' && (
        <div className="processor-param-group">
          <div className="processor-param-group">
            <label className="processor-label-text">目标宽度 (Width: {resizeWidth}px)</label>
            <input
              type="number"
              className="input-field processor-param-number-input"
              value={resizeWidth}
              onChange={(e) => setResizeWidth(e.target.value)}
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">目标高度 (Height: {resizeHeight}px)</label>
            <input
              type="number"
              className="input-field processor-param-number-input"
              value={resizeHeight}
              onChange={(e) => setResizeHeight(e.target.value)}
            />
          </div>
        </div>
      )}

      {activeOperator === 'dehazing' && (
        <div className="processor-param-group">
          <label className="processor-label-text">去雾系数 (Omega: {dehazingOmega})</label>
          <input
            type="range"
            min="0.5"
            max="1.0"
            step="0.05"
            value={dehazingOmega}
            onChange={(e) => setDehazingOmega(e.target.value)}
            className="processor-param-slider"
          />
        </div>
      )}

      {activeOperator === 'grabcut' && (
        <div className="processor-param-group">
          <label className="processor-label-text">GrabCut 迭代次数 (Iterations: {grabcutIterCount})</label>
          <input
            type="range"
            min="1"
            max="10"
            step="1"
            value={grabcutIterCount}
            onChange={(e) => setGrabcutIterCount(e.target.value)}
            className="processor-param-slider"
          />
        </div>
      )}

      {activeOperator === 'polygon_segmentation' && (
        <div className="processor-param-group">
          <div className="processor-param-group">
            <label className="processor-label-text">逼近系数 (Epsilon Ratio: {polygonEpsilonRatio})</label>
            <input
              type="range"
              min="0.005"
              max="0.1"
              step="0.005"
              value={polygonEpsilonRatio}
              onChange={(e) => setPolygonEpsilonRatio(e.target.value)}
              className="processor-param-slider"
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">最小轮廓面积 (Min Area: {polygonMinArea})</label>
            <input
              type="range"
              min="10"
              max="1000"
              step="10"
              value={polygonMinArea}
              onChange={(e) => setPolygonMinArea(e.target.value)}
              className="processor-param-slider"
            />
          </div>
        </div>
      )}

      {activeOperator === 'blur_detection' && (
        <div className="processor-param-group">
          <div className="processor-param-group">
            <label className="processor-label-text">模糊度检测阈值: {blurThreshold}</label>
            <input
              type="range"
              min="10"
              max="300"
              step="5"
              value={blurThreshold}
              onChange={(e) => setBlurThreshold(e.target.value)}
              className="processor-param-slider"
            />
            <span className="processor-param-subdesc">数值越低，允许的图像越模糊。通常推荐值为 100。</span>
          </div>
          <div className="processor-param-checkbox-row">
            <input
              type="checkbox"
              id="blur_mark_only"
              checked={cleanerMarkOnly}
              onChange={(e) => setCleanerMarkOnly(e.target.checked)}
              className="processor-param-checkbox"
            />
            <label htmlFor="blur_mark_only" className="processor-param-checkbox-label">仅打上视觉警示水印（不丢弃）</label>
          </div>
        </div>
      )}

      {activeOperator === 'duplicate_detection' && (
        <div className="processor-param-group">
          <div className="processor-param-group">
            <label className="processor-label-text">去重海明距离阈值: {dupThreshold}</label>
            <input
              type="range"
              min="0"
              max="15"
              step="1"
              value={dupThreshold}
              onChange={(e) => setDupThreshold(e.target.value)}
              className="processor-param-slider"
            />
            <span className="processor-param-subdesc">小于此海明距离时判定为高度相似。数值越小要求越精确。</span>
          </div>
          <div className="processor-param-checkbox-row">
            <input
              type="checkbox"
              id="dup_mark_only"
              checked={cleanerMarkOnly}
              onChange={(e) => setCleanerMarkOnly(e.target.checked)}
              className="processor-param-checkbox"
            />
            <label htmlFor="dup_mark_only" className="processor-param-checkbox-label">仅打上重复警示水印（不丢弃）</label>
          </div>
        </div>
      )}

      {activeOperator === 'histogram_matching' && (
        <div className="processor-param-group">
          <div className="processor-param-group">
            <label className="processor-label-text">参考图像路径</label>
            <input
              type="text"
              className="input-field processor-param-number-input"
              value={histRefPath}
              onChange={(e) => setHistRefPath(e.target.value)}
            />
            <span className="processor-param-subdesc">指定一幅色调参考图，若文件不存在会自动退化为常规均衡化。</span>
          </div>
        </div>
      )}

      {activeOperator === 'super_resolution' && (
        <div className="processor-param-group">
          <div className="processor-param-group">
            <label className="processor-label-text">超分辨率放大倍数 ({srScale}x)</label>
            <input
              type="range"
              min="1.5"
              max="4.0"
              step="0.5"
              value={srScale}
              onChange={(e) => setSrScale(parseFloat(e.target.value))}
              className="processor-param-slider"
            />
          </div>
          <div className="processor-param-checkbox-row">
            <input
              type="checkbox"
              id="sr_sharpen"
              checked={srSharpen}
              onChange={(e) => setSrSharpen(e.target.checked)}
              className="processor-param-checkbox"
            />
            <label htmlFor="sr_sharpen" className="processor-param-checkbox-label">启用拉普拉斯边缘细节增强</label>
          </div>
        </div>
      )}

      {activeOperator === 'reflection_removal' && (
        <div className="processor-param-group">
          <div className="processor-param-group">
            <label className="processor-label-text">灰度/亮度反光判定阈值: {reflectionThreshold}</label>
            <input
              type="range"
              min="150"
              max="255"
              step="1"
              value={reflectionThreshold}
              onChange={(e) => setReflectionThreshold(e.target.value)}
              className="processor-param-slider"
            />
            <span className="processor-param-subdesc">高于此灰度值的像素将被识别为反光白斑并进行插补还原。</span>
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">图像修复邻域半径: {reflectionRadius}px</label>
            <input
              type="range"
              min="1"
              max="20"
              step="1"
              value={reflectionRadius}
              onChange={(e) => setReflectionRadius(e.target.value)}
              className="processor-param-slider"
            />
            <span className="processor-param-subdesc">数值越大，覆盖白斑边缘的平滑度越强，但细节会产生轻微虚化。</span>
          </div>
        </div>
      )}

      {activeOperator === 'perspective_transform' && (
        <div className="processor-param-group">
          <div className="processor-param-group">
            <label className="processor-label-text">源顶点坐标 JSON 二维数组 (src_points)</label>
            <textarea
              className="input-field"
              style={{ fontFamily: 'monospace', minHeight: '75px', resize: 'vertical' }}
              value={perspectiveSrcPoints}
              onChange={(e) => setPerspectiveSrcPoints(e.target.value)}
            />
            <span className="processor-param-subdesc">格式：[[左上x,左上y], [右上x,右上y], [右下x,右下y], [左下x,left下y]]。可以使用 0~1.0 归一化比例坐标。</span>
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">矫正后输出图像宽度 (Width: {perspectiveWidth}px)</label>
            <input
              type="number"
              className="input-field"
              value={perspectiveWidth}
              onChange={(e) => setPerspectiveWidth(e.target.value)}
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">矫正后输出图像高度 (Height: {perspectiveHeight}px)</label>
            <input
              type="number"
              className="input-field"
              value={perspectiveHeight}
              onChange={(e) => setPerspectiveHeight(e.target.value)}
            />
          </div>
        </div>
      )}

      {activeOperator === 'hough_circles' && (
        <div className="processor-param-group">
          <div className="processor-param-group">
            <label className="processor-label-text">累加器分辨率倒数 (dp: {houghDp})</label>
            <input
              type="range"
              min="0.5"
              max="3.0"
              step="0.1"
              value={houghDp}
              onChange={(e) => setHoughDp(e.target.value)}
              className="processor-param-slider"
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">圆心最小像素距离 (min_dist: {houghMinDist}px)</label>
            <input
              type="range"
              min="10.0"
              max="300.0"
              step="5.0"
              value={houghMinDist}
              onChange={(e) => setHoughMinDist(e.target.value)}
              className="processor-param-slider"
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">圆心检测投票阈值 (param2: {houghParam2})</label>
            <input
              type="range"
              min="5.0"
              max="100.0"
              step="5.0"
              value={houghParam2}
              onChange={(e) => setHoughParam2(e.target.value)}
              className="processor-param-slider"
            />
            <span className="processor-param-subdesc">值越大判定要求越高（漏检增多）；值越小误检增多。</span>
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">圆最小半径 (min_radius: {houghMinRadius}px)</label>
            <input
              type="number"
              className="input-field"
              value={houghMinRadius}
              onChange={(e) => setHoughMinRadius(e.target.value)}
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">圆最大半径 (max_radius: {houghMaxRadius}px)</label>
            <input
              type="number"
              className="input-field"
              value={houghMaxRadius}
              onChange={(e) => setHoughMaxRadius(e.target.value)}
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">处理与输出模式</label>
            <select
              value={houghMode}
              onChange={(e) => setHoughMode(e.target.value)}
              className="input-field"
            >
              <option value="draw">绘制圆周叠加轮廓 (Draw Circles)</option>
              <option value="crop">裁剪出最大圆形区域 (Crop Largest)</option>
            </select>
          </div>
        </div>
      )}

      {activeOperator === 'ocr_enhance' && (
        <div className="processor-param-group">
          <div className="processor-param-group">
            <label className="processor-label-text">对比度受限阈值 (clip_limit: {ocrClipLimit})</label>
            <input
              type="range"
              min="1.0"
              max="10.0"
              step="0.5"
              value={ocrClipLimit}
              onChange={(e) => setOcrClipLimit(e.target.value)}
              className="processor-param-slider"
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">局部直方图网格大小: {ocrGridSize}x{ocrGridSize}</label>
            <input
              type="range"
              min="2"
              max="24"
              step="2"
              value={ocrGridSize}
              onChange={(e) => setOcrGridSize(e.target.value)}
              className="processor-param-slider"
            />
          </div>
          <div className="processor-param-group">
            <label className="processor-label-text">笔画锐化强度 (sharpen_strength: {ocrSharpenStrength}x)</label>
            <input
              type="range"
              min="0.0"
              max="5.0"
              step="0.1"
              value={ocrSharpenStrength}
              onChange={(e) => setOcrSharpenStrength(e.target.value)}
              className="processor-param-slider"
            />
            <span className="processor-param-subdesc">增强笔画对比度和轮廓清晰度，提升文字可读性和 OCR 识别精度。</span>
          </div>
        </div>
      )}

      {/* 通用 DAG 配置组 */}
      <div className="processor-param-group" style={{ marginTop: '15px', paddingTop: '15px', borderTop: '1px solid rgba(255,255,255,0.06)' }}>
        <div style={{ display: 'flex', gap: '10px' }}>
          <div style={{ flex: 1 }}>
            <label className="processor-label-text">节点唯一 ID (Node ID)</label>
            <input
              type="text"
              className="input-field"
              style={{ fontSize: '11px', height: '28px', marginTop: '4px' }}
              value={nodeId}
              placeholder="例如: node_resize"
              onChange={(e) => setNodeId(e.target.value)}
            />
          </div>
          <div style={{ flex: 1 }}>
            <label className="processor-label-text">依赖父节点 (Dependencies)</label>
            <input
              type="text"
              className="input-field"
              style={{ fontSize: '11px', height: '28px', marginTop: '4px' }}
              value={nodeDependencies}
              placeholder="例如: node_resize (逗号分隔)"
              onChange={(e) => setNodeDependencies(e.target.value)}
            />
          </div>
        </div>
        <span className="processor-param-subdesc">空着代表使用常规流水线串联模式。若指定引用参数，可以在其他算子中通过形如 $node_id 引用。</span>
      </div>
    </div>
  );
}
