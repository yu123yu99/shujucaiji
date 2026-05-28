import React from 'react';

/**
 * 标定画布面板组件
 * 符合 SOLID 单一职责原则，将图片挂载、Canvas手绘交互、赛博HUD瞄准准星以及画布底部保存操作整合封装
 */
export default function LabelerCanvas({
  selectedImage,
  images,
  taskType,
  imgLoaded,
  setImgLoaded,
  canvasRef,
  imageRef,
  hoverPos,
  setHoverPos,
  handleMouseDown,
  handleMouseMove,
  handleMouseUp,
  handlePrevImage,
  handleNextImage,
  handleSave
}) {
  if (!selectedImage) {
    return (
      <div className="double-bezel-outer">
        <div className="double-bezel-inner main-display-panel">
          <div className="labeler-empty-viewport">
            请先在左侧选择抓取的图片以开始标注
          </div>
        </div>
      </div>
    );
  }

  const currentIndex = images.findIndex(img => img.id === selectedImage.id);

  return (
    <div className="double-bezel-outer">
      <div className="double-bezel-inner main-display-panel">
        <div className="labeler-header">
          <button 
            onClick={handlePrevImage}
            disabled={currentIndex <= 0}
            className="btn-secondary labeler-nav-btn"
          >
            ◀ 上一张
          </button>
          
          <div className="labeler-header-info">
            <span className="labeler-header-title">
              正在标注: {selectedImage.filename.substring(0, 20)}{selectedImage.filename.length > 20 ? '...' : ''}
            </span>
            <span className="labeler-header-subtitle">
              当前模式: {taskType === 'classification' ? '图像分类' : taskType === 'detection' ? '目标检测' : '实例分割'} | 进度: {currentIndex + 1} / {images.length}
            </span>
          </div>
          
          <button 
            onClick={handleNextImage}
            disabled={currentIndex >= images.length - 1}
            className="btn-secondary labeler-nav-btn"
          >
            下一张 ▶
          </button>
        </div>

        {/* Canvas 绘图区域 */}
        <div className="canvas-wrapper">
          <div className="scanning-overlay"></div>
          <img 
            ref={imageRef}
            src={`/api/images/${selectedImage.id}/binary`}
            alt="src"
            style={{ display: 'none' }}
            onLoad={() => { setImgLoaded(true); }}
          />
          <canvas 
            ref={canvasRef}
            onMouseDown={handleMouseDown}
            onMouseMove={handleMouseMove}
            onMouseUp={handleMouseUp}
            onMouseLeave={() => setHoverPos(null)}
            className={`canvas-element ${(taskType === 'detection' || taskType === 'segmentation') ? 'labeler-canvas-element' : 'labeler-canvas-element-default'}`}
          />

          {/* 赛博 HUD 激光十字瞄准线与动态刻度反馈 */}
          {hoverPos && (taskType === 'detection' || taskType === 'segmentation') && (
            <>
              {/* 水平瞄准线 */}
              <div style={{
                position: 'absolute',
                left: 0,
                width: '100%',
                top: `${hoverPos.y}px`,
                height: '1px',
                background: 'rgba(16, 185, 129, 0.45)',
                boxShadow: '0 0 5px var(--accent-color)',
                pointerEvents: 'none',
                zIndex: 10
              }}></div>
              {/* 垂直瞄准线 */}
              <div style={{
                position: 'absolute',
                top: 0,
                height: '100%',
                left: `${hoverPos.x}px`,
                width: '1px',
                background: 'rgba(16, 185, 129, 0.45)',
                boxShadow: '0 0 5px var(--accent-color)',
                pointerEvents: 'none',
                zIndex: 10
              }}></div>
              {/* 瞄准发光圈 */}
              <div style={{
                position: 'absolute',
                left: `${hoverPos.x}px`,
                top: `${hoverPos.y}px`,
                transform: 'translate(-50%, -50%)',
                width: '18px',
                height: '18px',
                border: '1.5px solid var(--accent-color)',
                borderRadius: '50%',
                boxShadow: '0 0 10px var(--accent-color)',
                pointerEvents: 'none',
                zIndex: 10
              }}></div>
              {/* 实时坐标浮标 */}
              <div style={{
                position: 'absolute',
                left: `${hoverPos.x + 14}px`,
                top: `${hoverPos.y + 14}px`,
                background: '#05070c',
                border: '1px solid rgba(16, 185, 129, 0.45)',
                color: 'var(--accent-color)',
                fontSize: '9px',
                fontFamily: 'monospace',
                fontWeight: 'bold',
                padding: '3px 8px',
                borderRadius: '4px',
                pointerEvents: 'none',
                zIndex: 10,
                boxShadow: '0 4px 15px rgba(0,0,0,0.85), inset 0 1px 0 rgba(255,255,255,0.05)'
              }}>
                PX_X: {Math.round(hoverPos.x)} | PX_Y: {Math.round(hoverPos.y)}
              </div>
            </>
          )}
        </div>

        {/* 下部控制工具栏 */}
        <div className="labeler-bottom-bar">
          <span className="labeler-bottom-hint">
            {taskType === 'segmentation' ? '💡 双击画布或按 Enter/Esc 可快速闭合多边形' : '💡 鼠标左键拖拽可完成矩形选区'}
          </span>
          <button 
            onClick={handleSave} 
            className="btn-premium-action labeler-save-btn" 
          >
            <span>💾 保存当前图片标注</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="20 6 9 17 4 12"/>
              </svg>
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}
