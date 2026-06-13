export function BBoxTuningPanel({
  boxPos,
  setBoxPos,
  boxSize,
  setBoxSize,
  boxYaw,
  setBoxYaw
}) {
  return (
    <div className="glass-panel" style={{ padding: '12px', marginBottom: '12px', border: '1px dashed rgba(217, 184, 108, 0.4)', borderRadius: '8px', background: 'rgba(6, 8, 13, 0.6)', backdropFilter: 'blur(8px)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
        <span style={{ fontSize: '11px', color: '#d9b86c', fontWeight: 'bold' }}>🛸 3D 边界框 (BBox) 物理空间参数联合微调 HUD (3D BBox Tuning)</span>
        <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', fontFamily: 'monospace' }}>
          X: {boxPos.x.toFixed(2)} | Y: {boxPos.y.toFixed(2)} | Z: {boxPos.z.toFixed(2)}
        </span>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '10px', fontSize: '10px' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
            <span>中心 X (左右):</span>
            <span style={{ color: '#d9b86c', fontWeight: 'bold' }}>{boxPos.x.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-5.0"
            max="5.0"
            step="0.02"
            value={boxPos.x}
            onChange={(e) => setBoxPos(p => ({ ...p, x: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#d9b86c' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>中心 Y (前后):</span>
            <span style={{ color: '#d9b86c', fontWeight: 'bold' }}>{boxPos.y.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="1.0"
            max="10.0"
            step="0.05"
            value={boxPos.y}
            onChange={(e) => setBoxPos(p => ({ ...p, y: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#d9b86c' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>中心 Z (高低):</span>
            <span style={{ color: '#d9b86c', fontWeight: 'bold' }}>{boxPos.z.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-2.0"
            max="1.5"
            step="0.02"
            value={boxPos.z}
            onChange={(e) => setBoxPos(p => ({ ...p, z: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#d9b86c' }}
          />
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
            <span>宽度 W (Width):</span>
            <span style={{ color: '#10b981', fontWeight: 'bold' }}>{boxSize.w.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="0.4"
            max="3.0"
            step="0.05"
            value={boxSize.w}
            onChange={(e) => setBoxSize(p => ({ ...p, w: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#10b981' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>高度 H (Height):</span>
            <span style={{ color: '#10b981', fontWeight: 'bold' }}>{boxSize.h.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="0.5"
            max="4.0"
            step="0.05"
            value={boxSize.h}
            onChange={(e) => setBoxSize(p => ({ ...p, h: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#10b981' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>深度 D (Depth):</span>
            <span style={{ color: '#10b981', fontWeight: 'bold' }}>{boxSize.d.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="0.5"
            max="6.0"
            step="0.05"
            value={boxSize.d}
            onChange={(e) => setBoxSize(p => ({ ...p, d: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#10b981' }}
          />
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', justifyContent: 'center' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
            <span>航向角 Yaw (朝向):</span>
            <span style={{ color: '#8db7e8', fontWeight: 'bold' }}>{(boxYaw * 180 / Math.PI).toFixed(0)}°</span>
          </div>
          <input
            type="range"
            min="-3.14"
            max="3.14"
            step="0.02"
            value={boxYaw}
            onChange={(e) => setBoxYaw(parseFloat(e.target.value))}
            style={{ width: '100%', accentColor: '#8db7e8' }}
          />

          <div style={{ marginTop: '10px', background: 'rgba(217, 184, 108, 0.05)', padding: '5px 8px', borderRadius: '4px', border: '1px solid rgba(217, 184, 108, 0.1)', color: 'rgba(255,255,255,0.5)', lineHeight: '1.3' }}>
            💡 提示：在上方 2D 监控画面上按住 <b>Alt+鼠标左击</b> 目标中心，即可利用单目逆投影自动完成地面 3D 重新锚定！
          </div>
        </div>
      </div>
    </div>
  );
}
