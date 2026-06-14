export default function TripleViewAlignmentMonitor({
  showMonitorPanel,
  setShowMonitorPanel,
  bevCanvasRef,
  frontCanvasRef,
  sideCanvasRef,
  currentTheme,
  handlePointerDownGeneric,
  handlePointerMoveGeneric,
  handlePointerUp
}) {
  return (
    <div className={`glass-panel lidar-triple-monitor ${showMonitorPanel ? 'is-expanded' : 'is-collapsed'}`} style={{
      position: 'absolute',
      left: '14px',
      bottom: '14px',
      zIndex: 8,
      pointerEvents: 'auto'
    }}>
      <div
        className="lidar-triple-monitor-header"
      onClick={() => setShowMonitorPanel(p => !p)}
      title={showMonitorPanel ? "点击折叠三视图视口，释放 WebGL 三维空间" : "点击展开三视图视口，进行精密标定对齐"}
      >
        <span className="lidar-triple-monitor-title">
          三视图参考
        </span>
        <button
          type="button"
          className="lidar-triple-monitor-toggle"
        >
          {showMonitorPanel ? '折叠' : '展开'}
        </button>
      </div>

      <div className="lidar-triple-monitor-grid" style={{
        maxHeight: showMonitorPanel ? '104px' : '0px',
        opacity: showMonitorPanel ? 1 : 0,
      }}>
        <div className="lidar-triple-monitor-view">
          <canvas
            ref={bevCanvasRef}
            width={120}
            height={120}
            style={{
              border: '1px solid rgba(255,255,255,0.08)',
              borderRadius: '4px',
              backgroundColor: currentTheme === 'light' ? '#f1f5f9' : '#04060a',
              cursor: 'move'
            }}
            onPointerDown={(e) => handlePointerDownGeneric(e, 'bev')}
            onPointerMove={(e) => handlePointerMoveGeneric(e, 'bev')}
            onPointerUp={handlePointerUp}
            onPointerLeave={handlePointerUp}
          />
          <span>BEV (X-Y)</span>
        </div>
        <div className="lidar-triple-monitor-view">
          <canvas
            ref={frontCanvasRef}
            width={120}
            height={120}
            style={{
              border: '1px solid rgba(255,255,255,0.08)',
              borderRadius: '4px',
              backgroundColor: currentTheme === 'light' ? '#f1f5f9' : '#04060a',
              cursor: 'move'
            }}
            onPointerDown={(e) => handlePointerDownGeneric(e, 'front')}
            onPointerMove={(e) => handlePointerMoveGeneric(e, 'front')}
            onPointerUp={handlePointerUp}
            onPointerLeave={handlePointerUp}
          />
          <span>FRONT (X-Z)</span>
        </div>
        <div className="lidar-triple-monitor-view">
          <canvas
            ref={sideCanvasRef}
            width={120}
            height={120}
            style={{
              border: '1px solid rgba(255,255,255,0.08)',
              borderRadius: '4px',
              backgroundColor: currentTheme === 'light' ? '#f1f5f9' : '#04060a',
              cursor: 'move'
            }}
            onPointerDown={(e) => handlePointerDownGeneric(e, 'side')}
            onPointerMove={(e) => handlePointerMoveGeneric(e, 'side')}
            onPointerUp={handlePointerUp}
            onPointerLeave={handlePointerUp}
          />
          <span>SIDE (Y-Z)</span>
        </div>
      </div>
    </div>
  );
}
