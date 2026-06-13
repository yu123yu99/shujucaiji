/**
 * LidarCalibrationPanel 组件
 * 跨模态联合校准外参/内参标定微调参数表单面板。
 * 从 LidarPoint3DViewer.jsx 中解耦，实现 SOLID 原则的单一职责（SRP）与模块化。
 */
export default function LidarCalibrationPanel({
  calibPanelRef,
  showCalibPanel,
  calibration,
  setCalibration,
  handleSaveCalibrationSettings,
  isSavingCalibration
}) {
  return (
    <div
      ref={calibPanelRef}
      style={{
        width: '100%',
        backgroundColor: 'rgba(15, 23, 42, 0.4)',
        border: '1px solid rgba(255,255,255,0.06)',
        borderRadius: '12px',
        padding: showCalibPanel ? '15px' : '0',
        display: showCalibPanel ? 'flex' : 'none',
        flexDirection: 'column',
        gap: '15px'
      }}
    >
      <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#8db7e8', display: 'flex', alignItems: 'center', gap: '6px' }}>
        📐 相机与 3D 激光雷达传感器跨模态联合校准 (Camera-to-Lidar Calibration Matrix)
      </span>

      <div className="flex-row gap-15" style={{ flexWrap: 'wrap', width: '100%' }}>
        {/* 平移 T_x, T_y, T_z */}
        <div className="flex-column gap-5" style={{ flex: '1 1 23%', minWidth: '220px' }}>
          <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)', display: 'flex', justifyContent: 'space-between' }}>
            <span>外参平移向量 T (X/Y/Z) m</span>
            <span style={{ color: '#5eead4', fontFamily: 'monospace', fontWeight: 'bold' }}>[{calibration.T.x.toFixed(2)}, {calibration.T.y.toFixed(2)}, {calibration.T.z.toFixed(2)}]</span>
          </span>
          <div className="flex-column gap-8" style={{ background: 'rgba(255,255,255,0.01)', padding: '8px 10px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.03)' }}>
            <div className="flex-row gap-10 align-center">
              <span style={{ fontSize: '9px', width: '20px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>T.x</span>
              <input
                type="range"
                min="-3.0"
                max="3.0"
                step="0.01"
                value={calibration.T.x}
                onChange={(e) => setCalibration(c => ({ ...c, T: { ...c.T, x: parseFloat(e.target.value) || 0 } }))}
                style={{ flex: 1, height: '4px', cursor: 'pointer' }}
              />
            </div>
            <div className="flex-row gap-10 align-center">
              <span style={{ fontSize: '9px', width: '20px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>T.y</span>
              <input
                type="range"
                min="-3.0"
                max="5.0"
                step="0.01"
                value={calibration.T.y}
                onChange={(e) => setCalibration(c => ({ ...c, T: { ...c.T, y: parseFloat(e.target.value) || 0 } }))}
                style={{ flex: 1, height: '4px', cursor: 'pointer' }}
              />
            </div>
            <div className="flex-row gap-10 align-center">
              <span style={{ fontSize: '9px', width: '20px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>T.z</span>
              <input
                type="range"
                min="-3.0"
                max="3.0"
                step="0.01"
                value={calibration.T.z}
                onChange={(e) => setCalibration(c => ({ ...c, T: { ...c.T, z: parseFloat(e.target.value) || 0 } }))}
                style={{ flex: 1, height: '4px', cursor: 'pointer' }}
              />
            </div>
          </div>
        </div>

        {/* 相机内参 fx, fy */}
        <div className="flex-column gap-5" style={{ flex: '1 1 23%', minWidth: '200px' }}>
          <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)', display: 'flex', justifyContent: 'space-between' }}>
            <span>相机焦距 K.fx / K.fy (px)</span>
            <span style={{ color: '#5eead4', fontFamily: 'monospace', fontWeight: 'bold' }}>{calibration.K.fx.toFixed(0)}/{calibration.K.fy.toFixed(0)}</span>
          </span>
          <div className="flex-column gap-8" style={{ background: 'rgba(255,255,255,0.01)', padding: '8px 10px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.03)' }}>
            <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
              <span style={{ fontSize: '9px', width: '25px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>K.fx</span>
              <input
                type="range"
                min="100"
                max="1500"
                step="1"
                value={calibration.K.fx}
                onChange={(e) => setCalibration(c => ({ ...c, K: { ...c.K, fx: parseFloat(e.target.value) || 100 } }))}
                style={{ flex: 1, height: '4px', cursor: 'pointer' }}
              />
            </div>
            <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
              <span style={{ fontSize: '9px', width: '25px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>K.fy</span>
              <input
                type="range"
                min="100"
                max="1500"
                step="1"
                value={calibration.K.fy}
                onChange={(e) => setCalibration(c => ({ ...c, K: { ...c.K, fy: parseFloat(e.target.value) || 100 } }))}
                style={{ flex: 1, height: '4px', cursor: 'pointer' }}
              />
            </div>
          </div>
        </div>

        {/* 相机光心 cx, cy */}
        <div className="flex-column gap-5" style={{ flex: '1 1 23%', minWidth: '200px' }}>
          <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)', display: 'flex', justifyContent: 'space-between' }}>
            <span>光心原点 K.cx / K.cy (px)</span>
            <span style={{ color: '#5eead4', fontFamily: 'monospace', fontWeight: 'bold' }}>{calibration.K.cx.toFixed(0)}/{calibration.K.cy.toFixed(0)}</span>
          </span>
          <div className="flex-column gap-8" style={{ background: 'rgba(255,255,255,0.01)', padding: '8px 10px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.03)' }}>
            <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
              <span style={{ fontSize: '9px', width: '25px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>K.cx</span>
              <input
                type="range"
                min="50"
                max="960"
                step="1"
                value={calibration.K.cx}
                onChange={(e) => setCalibration(c => ({ ...c, K: { ...c.K, cx: parseFloat(e.target.value) || 0 } }))}
                style={{ flex: 1, height: '4px', cursor: 'pointer' }}
              />
            </div>
            <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
              <span style={{ fontSize: '9px', width: '25px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>K.cy</span>
              <input
                type="range"
                min="50"
                max="640"
                step="1"
                value={calibration.K.cy}
                onChange={(e) => setCalibration(c => ({ ...c, K: { ...c.K, cy: parseFloat(e.target.value) || 0 } }))}
                style={{ flex: 1, height: '4px', cursor: 'pointer' }}
              />
            </div>
          </div>
        </div>

        {/* 俯仰角 pitch 与 地平面 groundZ */}
        <div className="flex-column gap-5" style={{ flex: '1 1 23%', minWidth: '180px' }}>
          <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)', display: 'flex', justifyContent: 'space-between' }}>
            <span>俯仰 pitch (°) / 地面 (m)</span>
            <span style={{ color: '#5eead4', fontFamily: 'monospace', fontWeight: 'bold' }}>{calibration.pitch.toFixed(1)}°/{calibration.groundZ.toFixed(2)}m</span>
          </span>
          <div className="flex-column gap-8" style={{ background: 'rgba(255,255,255,0.01)', padding: '8px 10px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.03)' }}>
            <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
              <span style={{ fontSize: '9px', width: '32px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>pitch</span>
              <input
                type="range"
                min="-45.0"
                max="45.0"
                step="0.1"
                value={calibration.pitch}
                onChange={(e) => setCalibration(c => ({ ...c, pitch: parseFloat(e.target.value) || 0 }))}
                style={{ flex: 1, height: '4px', cursor: 'pointer' }}
              />
            </div>
            <div className="flex-row gap-10 align-center" style={{ height: '24px' }}>
              <span style={{ fontSize: '9px', width: '32px', color: 'rgba(255,255,255,0.3)', fontFamily: 'monospace' }}>grndZ</span>
              <input
                type="range"
                min="-3.0"
                max="1.0"
                step="0.05"
                value={calibration.groundZ}
                onChange={(e) => setCalibration(c => ({ ...c, groundZ: parseFloat(e.target.value) || -1.5 }))}
                style={{ flex: 1, height: '4px', cursor: 'pointer' }}
              />
            </div>
          </div>
        </div>
      </div>

      <div className="flex-row justify-end" style={{ width: '100%' }}>
        <button
          onClick={handleSaveCalibrationSettings}
          disabled={isSavingCalibration}
          className="btn-primary"
          style={{ padding: '6px 15px', fontSize: '11px', height: '28px', minWidth: '110px' }}
        >
          {isSavingCalibration ? "保存中..." : "🎯 写入配置文件"}
        </button>
      </div>
    </div>
  );
}
