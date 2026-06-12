import React from 'react';

/**
 * 标定画布面板组件
 * 符合 SOLID 单一职责原则，支持滚轮缩放、右键平移画布以及一键重置视图
 */
export default function LabelerCanvas({
  selectedImage,
  images,
  taskType,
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
  handleSave,
  // 注入的高级视图控制器 props
  zoom,
  panOffset,
  handleWheel,
  resetView,
  isReadOnly = false,
  useCloudOpenCV = false,
  activeFilter = 'raw',
  filterParams = {}
}) {
  const [isSmallScreen, setIsSmallScreen] = React.useState(
    typeof window !== 'undefined' ? window.innerWidth < 1200 : false
  );

  React.useEffect(() => {
    const handleResize = () => {
      setIsSmallScreen(window.innerWidth < 1200);
    };
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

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
  const hasTransformed = zoom !== 1.0 || panOffset.x !== 0 || panOffset.y !== 0;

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
              当前模式: {taskType === 'classification' ? '图像分类' : taskType === 'detection' ? '目标检测' : taskType === 'segmentation' ? '实例分割' : '3D点云联合标定'} | 进度: {currentIndex + 1} / {images.length}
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
        <div
          className="canvas-wrapper"
          onWheel={handleWheel}
          onContextMenu={(e) => e.preventDefault()} // 彻底屏蔽 Canvas 的右键菜单，确保右键平移极其顺滑
        >
          {isSmallScreen && (
            <div className="small-screen-warning-hud">
              <span className="small-screen-warning-icon">⚠️</span>
              <span>屏幕较窄 (低于1200px)，建议在宽屏设备上标定以保障高精度</span>
            </div>
          )}
          <div className="scanning-overlay"></div>
          <img
            ref={imageRef}
            src={useCloudOpenCV && activeFilter !== 'raw'
              ? `/api/images/${selectedImage.id}/filter?filter_type=${activeFilter}&omega=${filterParams.dehazing_omega || 0.95}&tmin=${filterParams.dehazing_tmin || 0.1}&threshold=${filterParams.binarization_threshold || 127}`
              : `/api/images/${selectedImage.id}/binary`
            }
            alt="src"
            style={{ display: 'none' }}
            onLoad={() => { setImgLoaded(true); }}
          />
          <canvas
            ref={canvasRef}
            onPointerDown={handleMouseDown}
            onPointerMove={handleMouseMove}
            onPointerUp={handleMouseUp}
            onPointerLeave={() => setHoverPos(null)}
            style={{ touchAction: 'none' }}
            className={`canvas-element ${(taskType === 'detection' || taskType === 'segmentation' || taskType === '3d_lidar') ? 'labeler-canvas-element' : 'labeler-canvas-element-default'}`}
          />

          {/* 赛博 HUD 激光十字瞄准线与动态刻度反馈 */}
          {hoverPos && (taskType === 'detection' || taskType === 'segmentation' || taskType === '3d_lidar') && (
            <>
              {/* 水平高精对齐瞄准虚线 */}
              <div style={{
                position: 'absolute',
                left: 0,
                width: '100%',
                top: `${hoverPos.y}px`,
                height: 0,
                borderTop: '1px dashed rgba(16, 185, 129, 0.55)',
                pointerEvents: 'none',
                zIndex: 10
              }}></div>
              {/* 垂直高精对齐瞄准虚线 */}
              <div style={{
                position: 'absolute',
                top: 0,
                height: '100%',
                left: `${hoverPos.x}px`,
                width: 0,
                borderLeft: '1px dashed rgba(16, 185, 129, 0.55)',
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

          {/* 实时视图缩放浮窗 HUD */}
          {hasTransformed && (
            <div style={{
              position: 'absolute',
              top: '12px',
              right: '12px',
              background: 'rgba(5, 7, 12, 0.85)',
              border: '1px solid rgba(16, 185, 129, 0.35)',
              color: 'var(--accent-color)',
              fontSize: '10px',
              fontFamily: 'monospace',
              padding: '4px 10px',
              borderRadius: '4px',
              pointerEvents: 'none',
              zIndex: 10,
              boxShadow: '0 0 10px rgba(16, 185, 129, 0.15)'
            }}>
              ZOOM: {Math.round(zoom * 100)}% | PAN: X:{Math.round(panOffset.x)} Y:{Math.round(panOffset.y)}
            </div>
          )}
        </div>

        {/* 下部控制工具栏 */}
        <div className="labeler-bottom-bar">
          <div className="flex-row align-center gap-10">
            <span className="labeler-bottom-hint">
              {taskType === '3d_lidar'
                ? '💡 按住 Alt 键左击图片任一点，3D BBox 将自动向地面反投影重定位到该点'
                : taskType === 'segmentation'
                  ? '💡 鼠标左击连续描点，Enter闭合；滚轮缩放，鼠标右键按下拖拽平移画布'
                  : '💡 鼠标左键拖拽框选；滚轮缩放，鼠标右键按下拖拽平移画布'}
            </span>
            {hasTransformed && (
              <button
                onClick={resetView}
                className="btn-secondary"
                style={{ padding: '2px 8px', fontSize: '10px', height: '22px', border: '1px solid rgba(16, 185, 129, 0.45)', color: 'var(--accent-color)' }}
                title="一键将缩放和平移还原为初始居中状态"
              >
                🔍 重置视图
              </button>
            )}
          </div>

          <button
            onClick={handleSave}
            className={`btn-premium-action labeler-save-btn ${isReadOnly ? 'btn-disabled' : ''}`}
            disabled={isReadOnly}
            style={isReadOnly ? { opacity: 0.5, cursor: 'not-allowed', background: '#1c1b22', border: '1px solid rgba(255,255,255,0.08)' } : {}}
          >
            <span>{isReadOnly ? '🔒 图像正被他人编辑 (只读)' : '💾 保存当前图片标注'}</span>
            {!isReadOnly && (
              <span className="btn-icon-circle">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="20 6 9 17 4 12"/>
                </svg>
              </span>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
