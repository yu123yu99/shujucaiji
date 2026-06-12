import React from 'react';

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
    <div className="glass-panel" style={{
      position: 'absolute',
      top: '15px',
      left: '15px',
      zIndex: 8,
      pointerEvents: 'auto', // 启用交互以允许点击切换
      display: 'flex',
      flexDirection: 'column',
      gap: '8px',
      padding: '10px',
      border: '1px solid var(--border-color)',
      boxShadow: 'var(--shadow-md)'
    }}>
      <div style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        borderBottom: '1px solid var(--border-color)',
        paddingBottom: '5px',
        marginBottom: '2px',
        width: '376px',
        fontFamily: 'Outfit, sans-serif',
        cursor: 'pointer',
        userSelect: 'none'
      }}
      onClick={() => setShowMonitorPanel(p => !p)}
      title={showMonitorPanel ? "点击折叠三视图视口，释放 WebGL 三维空间" : "点击展开三视图视口，进行精密标定对齐"}
      >
        <span style={{ fontSize: '9px', color: '#00f6ff', letterSpacing: '0.5px', fontWeight: 'bold' }}>
          🛰️ TRIPLE-VIEW ALIGNMENT MONITOR
        </span>
        <button
          type="button"
          style={{
            background: 'rgba(0, 246, 255, 0.08)',
            border: '1px solid rgba(0, 246, 255, 0.3)',
            color: '#00f6ff',
            borderRadius: '4px',
            fontSize: '9px',
            cursor: 'pointer',
            padding: '1px 5px',
            fontWeight: 'bold',
            display: 'flex',
            alignItems: 'center',
            fontFamily: 'monospace'
          }}
        >
          {showMonitorPanel ? '[-] 折叠' : '[+] 展开'}
        </button>
      </div>

      <div style={{
        display: 'flex',
        gap: '8px',
        maxHeight: showMonitorPanel ? '150px' : '0px',
        opacity: showMonitorPanel ? 1 : 0,
        overflow: 'hidden',
        transition: 'all 0.35s cubic-bezier(0.4, 0, 0.2, 1)'
      }}>
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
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
          <span style={{ fontSize: '8px', color: 'rgba(255,255,255,0.4)', marginTop: '2px', fontFamily: 'monospace' }}>BEV (X-Y)</span>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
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
          <span style={{ fontSize: '8px', color: 'rgba(255,255,255,0.4)', marginTop: '2px', fontFamily: 'monospace' }}>FRONT (X-Z)</span>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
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
          <span style={{ fontSize: '8px', color: 'rgba(255,255,255,0.4)', marginTop: '2px', fontFamily: 'monospace' }}>SIDE (Y-Z)</span>
        </div>
      </div>
    </div>
  );
}
