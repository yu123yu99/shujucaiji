export function CalibrationControlPanel({
  calibration,
  setCalibration,
  handleSaveCalibration
}) {
  return (
    <div className="glass-panel" style={{ padding: '12px', marginBottom: '12px', border: '1px dashed rgba(34, 211, 238, 0.4)', borderRadius: '8px', background: 'rgba(6, 8, 13, 0.6)', backdropFilter: 'blur(8px)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
        <span style={{ fontSize: '11px', color: '#8db7e8', fontWeight: 'bold' }}>📐 标定外参/内参目视半自动微调 (HUD Extrinsic/Intrinsic Calibration)</span>
        <button
          type="button"
          className="btn-premium-action"
          style={{ padding: '2px 8px', fontSize: '10px', height: '20px', background: 'rgba(34, 211, 238, 0.15)', borderColor: 'rgba(34, 211, 238, 0.4)' }}
          onClick={handleSaveCalibration}
        >
          <span>保存标定矩阵</span>
        </button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '10px', fontSize: '10px' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
            <span>外参平移 Tx (左/右):</span>
            <span style={{ color: '#8db7e8', fontWeight: 'bold' }}>{calibration.T.x.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-2.0"
            max="2.0"
            step="0.05"
            value={calibration.T.x}
            onChange={(e) => setCalibration(p => ({ ...p, T: { ...p.T, x: parseFloat(e.target.value) } }))}
            style={{ width: '100%', accentColor: '#8db7e8' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>外参平移 Ty (下/上):</span>
            <span style={{ color: '#8db7e8', fontWeight: 'bold' }}>{calibration.T.y.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-2.0"
            max="2.0"
            step="0.05"
            value={calibration.T.y}
            onChange={(e) => setCalibration(p => ({ ...p, T: { ...p.T, y: parseFloat(e.target.value) } }))}
            style={{ width: '100%', accentColor: '#8db7e8' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>外参平移 Tz (后/前):</span>
            <span style={{ color: '#8db7e8', fontWeight: 'bold' }}>{calibration.T.z.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-3.0"
            max="0.0"
            step="0.05"
            value={calibration.T.z}
            onChange={(e) => setCalibration(p => ({ ...p, T: { ...p.T, z: parseFloat(e.target.value) } }))}
            style={{ width: '100%', accentColor: '#8db7e8' }}
          />
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
            <span>外参俯仰 Pitch (倾角):</span>
            <span style={{ color: '#d9b86c', fontWeight: 'bold' }}>{calibration.pitch.toFixed(1)}°</span>
          </div>
          <input
            type="range"
            min="-30.0"
            max="45.0"
            step="0.5"
            value={calibration.pitch}
            onChange={(e) => setCalibration(p => ({ ...p, pitch: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#d9b86c' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>地面基准高度 Z:</span>
            <span style={{ color: '#d9b86c', fontWeight: 'bold' }}>{calibration.groundZ.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-3.0"
            max="-0.5"
            step="0.05"
            value={calibration.groundZ}
            onChange={(e) => setCalibration(p => ({ ...p, groundZ: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#d9b86c' }}
          />
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
            <span>内参焦距 fx / fy (Focal):</span>
            <span style={{ color: '#eab308', fontWeight: 'bold' }}>{calibration.K.fx.toFixed(0)} px</span>
          </div>
          <input
            type="range"
            min="200"
            max="1000"
            step="5"
            value={calibration.K.fx}
            onChange={(e) => {
              const val = parseFloat(e.target.value);
              setCalibration(p => ({ ...p, K: { ...p.K, fx: val, fy: val } }));
            }}
            style={{ width: '100%', accentColor: '#eab308' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>内参中心 cx (水平):</span>
            <span style={{ color: '#eab308', fontWeight: 'bold' }}>{calibration.K.cx.toFixed(0)} px</span>
          </div>
          <input
            type="range"
            min="200"
            max="450"
            step="2"
            value={calibration.K.cx}
            onChange={(e) => setCalibration(p => ({ ...p, K: { ...p.K, cx: parseFloat(e.target.value) } }))}
            style={{ width: '100%', accentColor: '#eab308' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>内参中心 cy (垂直):</span>
            <span style={{ color: '#eab308', fontWeight: 'bold' }}>{calibration.K.cy.toFixed(0)} px</span>
          </div>
          <input
            type="range"
            min="150"
            max="330"
            step="2"
            value={calibration.K.cy}
            onChange={(e) => setCalibration(p => ({ ...p, K: { ...p.K, cy: parseFloat(e.target.value) } }))}
            style={{ width: '100%', accentColor: '#eab308' }}
          />
        </div>
      </div>
    </div>
  );
}
