import React from 'react';
import HlsVideoPlayer from './HlsVideoPlayer';

/**
 * 图像/视频效果对比画布视口组件
 * 符合 SOLID 单一职责原则，内聚了拉帘对比渲染、视频 Live 推理流、转码视频播放等展示层逻辑
 */
export default function ProcessorCanvas({
  activeMode,
  selectedImage,
  processedPath,
  loading,
  compareSliderVal,
  setCompareSliderVal,
  selectedVideo,
  livePreviewActive,
  setLivePreviewActive,
  selectedYoloModel,
  setSelectedYoloModel,
  processedVideoPath,
  processedVideoHlsPath,
  videoProgress
}) {
  return (
    <div className="double-bezel-outer">
      <div className="double-bezel-inner main-display-panel">
        <div className="processor-viewport-title-row">
          <h3 className="processor-viewport-title">双视口效果比对</h3>
          {activeMode === 'video' && selectedVideo && (
            <div className="processor-video-preview-toggle-row">
              <input 
                type="checkbox" 
                id="live_preview_toggle" 
                checked={livePreviewActive}
                onChange={(e) => {
                  setLivePreviewActive(e.target.checked);
                }}
                className="processor-video-preview-toggle-checkbox"
              />
              <label htmlFor="live_preview_toggle" className="processor-video-preview-toggle-label">
                🚀 开启实时 AI 融合预览流
              </label>
            </div>
          )}
        </div>
        
        {activeMode === 'image' ? (
          /* ========================================================
             图片处理视口
             ======================================================== */
          !selectedImage ? (
            <div className="processor-empty-viewport-text">
              请先在“即时爬取”选中一张图片以进行预处理比对
            </div>
          ) : (
            <div className="viewport-grid" style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
              {processedPath && !loading ? (
                /* 赛博拉帘实时滑动对比 */
                <div className="viewport-box flex-1 overflow-hidden transition-item" style={{ display: 'flex', flexDirection: 'column', gap: '8px', minHeight: 0 }}>
                  <span className="processor-viewport-box-label" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span>↔️ 拖拉中线比对（左：原图 | 右：处理后）</span>
                    <span style={{ color: 'var(--accent-color)', fontWeight: 'bold' }}>对比比例: {compareSliderVal}%</span>
                  </span>
                  <div className="viewport-frame active" style={{ flex: 1, position: 'relative', overflow: 'hidden', minHeight: '350px', background: '#020305' }}>
                    
                    {/* 1. 原始图片（作为打底） */}
                    <img 
                      src={`/api/images/${selectedImage.id}/binary`}
                      alt="original"
                      className="viewport-image"
                      style={{ width: '100%', height: '100%', objectFit: 'contain', pointerEvents: 'none', position: 'absolute', top: 0, left: 0 }}
                    />
                    <div style={{ position: 'absolute', top: '12px', left: '12px', background: 'rgba(5, 7, 12, 0.85)', border: '1px solid rgba(255,255,255,0.06)', padding: '4px 10px', borderRadius: '4px', fontSize: '9px', color: 'var(--text-secondary)', zIndex: 3, letterSpacing: '0.08em', fontWeight: 600 }}>
                      ORIGINAL
                    </div>

                    {/* 2. 处理后图片（利用 clipPath 进行裁切可见度） */}
                    <img 
                      src={processedPath} 
                      alt="processed"
                      className="viewport-image"
                      style={{ 
                        width: '100%', 
                        height: '100%', 
                        objectFit: 'contain', 
                        pointerEvents: 'none', 
                        position: 'absolute', 
                        top: 0, 
                        left: 0,
                        clipPath: `inset(0 0 0 ${compareSliderVal}%)`,
                        zIndex: 2 
                      }}
                    />
                    <div style={{ position: 'absolute', top: '12px', right: '12px', background: 'rgba(16, 185, 129, 0.18)', border: '1px solid rgba(16, 185, 129, 0.35)', padding: '4px 10px', borderRadius: '4px', fontSize: '9px', color: 'var(--accent-color)', textShadow: '0 0 6px rgba(16, 185, 129, 0.4)', zIndex: 3, letterSpacing: '0.08em', fontWeight: 600 }}>
                      PROCESSED
                    </div>

                    {/* 3. 中线发光柱 */}
                    <div style={{ 
                      position: 'absolute', 
                      top: 0, 
                      bottom: 0, 
                      left: `${compareSliderVal}%`, 
                      width: '1.5px', 
                      background: 'var(--accent-color)', 
                      boxShadow: '0 0 12px var(--accent-color)',
                      zIndex: 4, 
                      pointerEvents: 'none' 
                    }}></div>

                    {/* 4. 控制拉帘的隐藏 slider */}
                    <input 
                      type="range" 
                      min="0" 
                      max="100" 
                      value={compareSliderVal} 
                      onChange={(e) => setCompareSliderVal(parseInt(e.target.value))}
                      style={{ position: 'absolute', top: 0, left: 0, width: '100%', height: '100%', opacity: 0, cursor: 'ew-resize', zIndex: 5 }}
                    />

                    {/* 5. 拖拽把手 */}
                    <div style={{ 
                      position: 'absolute', 
                      top: '50%', 
                      left: `${compareSliderVal}%`, 
                      transform: 'translate(-50%, -50%)', 
                      width: '30px', 
                      height: '30px', 
                      borderRadius: '50%', 
                      background: '#0a0e17', 
                      border: '1.5px solid var(--accent-color)', 
                      boxShadow: '0 0 15px rgba(16, 185, 129, 0.6), inset 0 1px 0 rgba(255,255,255,0.1)', 
                      display: 'flex', 
                      alignItems: 'center', 
                      justifyContent: 'center', 
                      pointerEvents: 'none', 
                      zIndex: 4 
                    }}>
                      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="var(--accent-color)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M8 7l-5 5 5 5M16 17l5-5-5-5"/>
                      </svg>
                    </div>

                    <div className="scanning-overlay"></div>
                  </div>
                </div>
              ) : (
                /* 平铺对比或者加载中 */
                <div className="viewport-grid" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '24px', flex: 1, minHeight: 0 }}>
                  {/* 左侧：原图 */}
                  <div className="viewport-box">
                    <span className="processor-viewport-box-label">原始图片: {selectedImage.filename}</span>
                    <div className="viewport-frame">
                      <img 
                        src={`/api/images/${selectedImage.id}/binary`}
                        alt="original"
                        className="viewport-image"
                      />
                    </div>
                  </div>

                  {/* 右侧：效果图 */}
                  <div className="viewport-box">
                    <span className="processor-viewport-box-label">处理后预估预览:</span>
                    <div className={`viewport-frame ${processedPath ? 'active' : ''}`}>
                      {loading && (
                        <div className="processor-loading-overlay">
                          <span className="processor-loading-spinner-img"></span>
                          <span className="processor-loading-text">图像重建与算法计算中...</span>
                        </div>
                      )}
                      <div className="processor-empty-preview-hint">
                        组装左侧 Pipeline 并执行，此处预览效果
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )
        ) : (
          /* ========================================================
             视频处理视口
             ======================================================== */
          !selectedVideo ? (
            <div className="processor-empty-viewport-text">
              请先在左侧选择已采集视频，或上传本地视频文件以进行预处理
            </div>
          ) : (
            <div className="viewport-grid">
              {/* 左侧：原视频或AI融合流 */}
              <div className="viewport-box">
                <span className="processor-viewport-box-label">
                  {livePreviewActive ? '🎨 实时 AI 融合推理检测画面:' : `原始采集视频: ${selectedVideo.filename}`}
                </span>
                
                {livePreviewActive ? (
                  // 融合检测流 (流光边框激活)
                  <div className="viewport-frame active glow-border-active">
                    <img 
                      src={`/api/video-feed?video_path=${encodeURIComponent(selectedVideo.local_path)}&model_path=${encodeURIComponent(selectedYoloModel)}`}
                      alt="AI live preview"
                      className="viewport-image"
                      onError={(e) => {
                        e.target.style.display = 'none';
                        e.currentTarget.parentElement.querySelector('.processor-live-error-panel').style.display = 'flex';
                      }}
                    />
                    <div className="processor-live-error-panel">
                      <span>⚠️ 实时 AI 推理异常中断</span>
                      <span className="processor-live-error-subtext">请检查所选 ONNX 模型是否属于 YOLO 目标检测类型</span>
                    </div>
                    <div className="processor-live-badge">
                      <span className="processor-live-badge-dot"></span>
                      LIVE PREVIEW
                    </div>
                  </div>
                ) : (
                  // 常规原视频
                  <div className="viewport-frame">
                    <HlsVideoPlayer 
                      src={`/api/video-stream?path=${encodeURIComponent(selectedVideo.local_path)}`}
                      hlsSrc={selectedVideo.hls_path}
                      className="processor-video-element"
                    />
                  </div>
                )}
              </div>

              {/* 右侧：处理后视频 */}
              <div className="viewport-box">
                <span className="processor-viewport-box-label">处理后视频 (Pipeline Reconstruction):</span>
                <div className="viewport-frame">
                  {processedVideoPath && <div className="scanning-overlay"></div>}
                  {loading && (
                    <div className="processor-loading-overlay">
                      <span className="processor-loading-spinner-img" style={{ borderTopColor: 'var(--accent-color)' }}></span>
                      <span className="processor-loading-text">
                        后台视频多帧重建转码中... {videoProgress > 0 ? `${videoProgress}%` : ''}
                      </span>
                    </div>
                  )}
                  {processedVideoPath ? (
                    <HlsVideoPlayer 
                      src={processedVideoPath} 
                      hlsSrc={processedVideoHlsPath}
                      className="processor-video-element"
                    />
                  ) : (
                    <div className="processor-empty-preview-hint" style={{ textAlign: 'center', padding: '24px' }}>
                      {livePreviewActive 
                        ? '实时预览开启中，如果需要渲染物理视频文件，请先关闭实时预览并执行 Pipeline。' 
                        : '添加 Pipeline 算子并点击“执行预处理”开始离线多帧渲染。'}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )
        )}
      </div>
    </div>
  );
}
