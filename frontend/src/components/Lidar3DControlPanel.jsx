/**
 * 3D 标定微调与时序外推控制大盘组件
 * 遵循 SOLID 单一职责原则，将原本高度密集的 3D 点云标注和外参标定逻辑抽取解耦，保障 UI 的流畅和高维护度。
 */
export function CalibrationControlPanel({
  calibration,
  setCalibration,
  handleSaveCalibration
}) {
  return (
    <div className="glass-panel" style={{ padding: '12px', marginBottom: '12px', border: '1px dashed rgba(34, 211, 238, 0.4)', borderRadius: '8px', background: 'rgba(6, 8, 13, 0.6)', backdropFilter: 'blur(8px)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
        <span style={{ fontSize: '11px', color: '#22d3ee', fontWeight: 'bold' }}>📐 标定外参/内参目视半自动微调 (HUD Extrinsic/Intrinsic Calibration)</span>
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
            <span style={{ color: '#22d3ee', fontWeight: 'bold' }}>{calibration.T.x.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-2.0"
            max="2.0"
            step="0.05"
            value={calibration.T.x}
            onChange={(e) => setCalibration(p => ({ ...p, T: { ...p.T, x: parseFloat(e.target.value) } }))}
            style={{ width: '100%', accentColor: '#22d3ee' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>外参平移 Ty (下/上):</span>
            <span style={{ color: '#22d3ee', fontWeight: 'bold' }}>{calibration.T.y.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-2.0"
            max="2.0"
            step="0.05"
            value={calibration.T.y}
            onChange={(e) => setCalibration(p => ({ ...p, T: { ...p.T, y: parseFloat(e.target.value) } }))}
            style={{ width: '100%', accentColor: '#22d3ee' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>外参平移 Tz (后/前):</span>
            <span style={{ color: '#22d3ee', fontWeight: 'bold' }}>{calibration.T.z.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-3.0"
            max="0.0"
            step="0.05"
            value={calibration.T.z}
            onChange={(e) => setCalibration(p => ({ ...p, T: { ...p.T, z: parseFloat(e.target.value) } }))}
            style={{ width: '100%', accentColor: '#22d3ee' }}
          />
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
            <span>外参俯仰 Pitch (倾角):</span>
            <span style={{ color: '#a855f7', fontWeight: 'bold' }}>{calibration.pitch.toFixed(1)}°</span>
          </div>
          <input
            type="range"
            min="-30.0"
            max="45.0"
            step="0.5"
            value={calibration.pitch}
            onChange={(e) => setCalibration(p => ({ ...p, pitch: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#a855f7' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>地面基准高度 Z:</span>
            <span style={{ color: '#a855f7', fontWeight: 'bold' }}>{calibration.groundZ.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-3.0"
            max="-0.5"
            step="0.05"
            value={calibration.groundZ}
            onChange={(e) => setCalibration(p => ({ ...p, groundZ: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#a855f7' }}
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

export function BBoxTuningPanel({
  boxPos,
  setBoxPos,
  boxSize,
  setBoxSize,
  boxYaw,
  setBoxYaw
}) {
  return (
    <div className="glass-panel" style={{ padding: '12px', marginBottom: '12px', border: '1px dashed rgba(168, 85, 247, 0.4)', borderRadius: '8px', background: 'rgba(6, 8, 13, 0.6)', backdropFilter: 'blur(8px)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
        <span style={{ fontSize: '11px', color: '#a855f7', fontWeight: 'bold' }}>🛸 3D 边界框 (BBox) 物理空间参数联合微调 HUD (3D BBox Tuning)</span>
        <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', fontFamily: 'monospace' }}>
          X: {boxPos.x.toFixed(2)} | Y: {boxPos.y.toFixed(2)} | Z: {boxPos.z.toFixed(2)}
        </span>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '10px', fontSize: '10px' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)' }}>
            <span>中心 X (左右):</span>
            <span style={{ color: '#a855f7', fontWeight: 'bold' }}>{boxPos.x.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-5.0"
            max="5.0"
            step="0.02"
            value={boxPos.x}
            onChange={(e) => setBoxPos(p => ({ ...p, x: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#a855f7' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>中心 Y (前后):</span>
            <span style={{ color: '#a855f7', fontWeight: 'bold' }}>{boxPos.y.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="1.0"
            max="10.0"
            step="0.05"
            value={boxPos.y}
            onChange={(e) => setBoxPos(p => ({ ...p, y: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#a855f7' }}
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.6)', marginTop: '4px' }}>
            <span>中心 Z (高低):</span>
            <span style={{ color: '#a855f7', fontWeight: 'bold' }}>{boxPos.z.toFixed(2)}m</span>
          </div>
          <input
            type="range"
            min="-2.0"
            max="1.5"
            step="0.02"
            value={boxPos.z}
            onChange={(e) => setBoxPos(p => ({ ...p, z: parseFloat(e.target.value) }))}
            style={{ width: '100%', accentColor: '#a855f7' }}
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
            <span style={{ color: '#22d3ee', fontWeight: 'bold' }}>{(boxYaw * 180 / Math.PI).toFixed(0)}°</span>
          </div>
          <input
            type="range"
            min="-3.14"
            max="3.14"
            step="0.02"
            value={boxYaw}
            onChange={(e) => setBoxYaw(parseFloat(e.target.value))}
            style={{ width: '100%', accentColor: '#22d3ee' }}
          />

          <div style={{ marginTop: '10px', background: 'rgba(168, 85, 247, 0.05)', padding: '5px 8px', borderRadius: '4px', border: '1px solid rgba(168, 85, 247, 0.1)', color: 'rgba(255,255,255,0.5)', lineHeight: '1.3' }}>
            💡 提示：在上方 2D 监控画面上按住 <b>Alt+鼠标左击</b> 目标中心，即可利用单目逆投影自动完成地面 3D 重新锚定！
          </div>
        </div>
      </div>
    </div>
  );
}

export function ExtrapolationHUD({
  extrapolateFrames,
  setExtrapolateFrames,
  extrapolateVLong,
  setExtrapolateVLong,
  extrapolateVLat,
  setExtrapolateVLat,
  handleTemporalExtrapolate,
  isExtrapolating,
  modelType,
  setModelType,
  qNoise,
  setQNoise,
  rNoise,
  setRNoise,
  extrapolateALong,
  setExtrapolateALong,
  extrapolateALat,
  setExtrapolateALat
}) {
  return (
    <div style={{
      marginTop: '15px',
      padding: '16px 20px',
      background: 'rgba(6, 10, 18, 0.75)',
      border: '1.5px solid rgba(34, 211, 238, 0.25)',
      borderRadius: '12px',
      boxShadow: '0 8px 32px 0 rgba(0, 0, 0, 0.37), 0 0 15px 0 rgba(34, 211, 238, 0.08)',
      backdropFilter: 'blur(10px)',
      color: '#fff',
      transition: 'all 0.3s ease'
    }}>
      {/* 头部标题与发光点 */}
      <div style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        fontSize: '12px',
        color: '#22d3ee',
        letterSpacing: '0.8px',
        fontWeight: 'bold',
        borderBottom: '1px solid rgba(255,255,255,0.08)',
        paddingBottom: '8px',
        marginBottom: '12px',
        fontFamily: 'Orbitron, monospace'
      }}>
        <span>🚀 TEMPORAL 3D TRACKING & KALMAN EXTRAPOLATION HUD</span>
        <span style={{
          display: 'inline-block',
          width: '8px',
          height: '8px',
          borderRadius: '50%',
          backgroundColor: modelType === 'ca' ? '#a855f7' : '#eab308',
          boxShadow: modelType === 'ca' ? '0 0 10px #a855f7' : '0 0 10px #eab308'
        }}></span>
      </div>

      {/* 运动学模型模式选择器 */}
      <div style={{ marginBottom: '12px' }}>
        <span style={{ display: 'block', fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '5px' }}>选择卡尔曼滤波核心运动模型 (Kalman Motion Model)</span>
        <div style={{ display: 'flex', gap: '8px' }}>
          <button
            type="button"
            onClick={() => setModelType('ca')}
            style={{
              flex: 1,
              padding: '6px',
              fontSize: '10px',
              fontWeight: 'bold',
              borderRadius: '6px',
              cursor: 'pointer',
              border: '1px solid ' + (modelType === 'ca' ? '#a855f7' : 'rgba(255,255,255,0.1)'),
              background: modelType === 'ca' ? 'rgba(168, 85, 247, 0.15)' : 'transparent',
              color: modelType === 'ca' ? '#d8b4fe' : 'rgba(255,255,255,0.6)',
              transition: 'all 0.2s ease',
              boxShadow: modelType === 'ca' ? '0 0 10px rgba(168, 85, 247, 0.1)' : 'none'
            }}
          >
            🌀 9D CA (恒加速度卡尔曼)
          </button>
          <button
            type="button"
            onClick={() => setModelType('ctrv')}
            style={{
              flex: 1,
              padding: '6px',
              fontSize: '10px',
              fontWeight: 'bold',
              borderRadius: '6px',
              cursor: 'pointer',
              border: '1px solid ' + (modelType === 'ctrv' ? '#eab308' : 'rgba(255,255,255,0.1)'),
              background: modelType === 'ctrv' ? 'rgba(234, 179, 8, 0.15)' : 'transparent',
              color: modelType === 'ctrv' ? '#fde047' : 'rgba(255,255,255,0.6)',
              transition: 'all 0.2s ease',
              boxShadow: modelType === 'ctrv' ? '0 0 10px rgba(234, 179, 8, 0.1)' : 'none'
            }}
          >
            🧭 6D CTRV (恒定转弯率卡尔曼)
          </button>
        </div>
        <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginTop: '4px', fontStyle: 'italic' }}>
          {modelType === 'ca'
            ? '✓ CA模式：融合 3D 纵向/侧向加速度预测，弯道处瞬时偏航角 Yaw 朝向自适应切向随动，物理轨迹极其丝滑。'
            : '✓ CTRV模式：基于非线性恒速和恒转弯率状态约束，适合常规稳定车道线或定常曲率半径预测。'}
        </div>
      </div>

      {/* 速度向量控制 */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '10px', marginBottom: '12px' }}>
        <div>
          <label style={{ display: 'block', fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '3px' }}>外推帧数 (Frames)</label>
          <input
            type="number"
            min="1"
            max="15"
            value={extrapolateFrames}
            onChange={(e) => setExtrapolateFrames(parseInt(e.target.value) || 5)}
            style={{ width: '100%', padding: '4px 6px', background: '#090d16', border: '1px solid rgba(255,255,255,0.15)', color: '#fff', fontSize: '10px', borderRadius: '4px', fontFamily: 'monospace' }}
          />
        </div>
        <div>
          <label style={{ display: 'block', fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '3px' }}>纵向速度 (v_long m/f)</label>
          <input
            type="number"
            step="0.05"
            value={extrapolateVLong}
            onChange={(e) => setExtrapolateVLong(parseFloat(e.target.value) || 0.0)}
            style={{ width: '100%', padding: '4px 6px', background: '#090d16', border: '1px solid rgba(255,255,255,0.15)', color: '#fff', fontSize: '10px', borderRadius: '4px', fontFamily: 'monospace' }}
          />
        </div>
        <div>
          <label style={{ display: 'block', fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '3px' }}>侧向速度 (v_lat m/f)</label>
          <input
            type="number"
            step="0.05"
            value={extrapolateVLat}
            onChange={(e) => setExtrapolateVLat(parseFloat(e.target.value) || 0.0)}
            style={{ width: '100%', padding: '4px 6px', background: '#090d16', border: '1px solid rgba(255,255,255,0.15)', color: '#fff', fontSize: '10px', borderRadius: '4px', fontFamily: 'monospace' }}
          />
        </div>
      </div>

      {/* 加速度向量控制 [CA 模式专属，条件渲染淡入] */}
      {modelType === 'ca' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '10px', marginBottom: '12px', borderLeft: '2px solid #a855f7', paddingLeft: '8px' }}>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '3px' }}>
              <span>纵向加速度 a_long:</span>
              <span style={{ color: '#a855f7', fontWeight: 'bold' }}>{extrapolateALong.toFixed(2)} m/f²</span>
            </div>
            <input
              type="range"
              min="-2.0"
              max="2.0"
              step="0.05"
              value={extrapolateALong}
              onChange={(e) => setExtrapolateALong(parseFloat(e.target.value))}
              style={{ width: '100%', accentColor: '#a855f7' }}
            />
          </div>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '3px' }}>
              <span>侧向加速度 a_lat:</span>
              <span style={{ color: '#a855f7', fontWeight: 'bold' }}>{extrapolateALat.toFixed(2)} m/f²</span>
            </div>
            <input
              type="range"
              min="-2.0"
              max="2.0"
              step="0.05"
              value={extrapolateALat}
              onChange={(e) => setExtrapolateALat(parseFloat(e.target.value))}
              style={{ width: '100%', accentColor: '#a855f7' }}
            />
          </div>
        </div>
      )}

      {/* 卡尔曼滤波物理响应交互调试滑块 */}
      <div style={{
        borderTop: '1px solid rgba(255,255,255,0.06)',
        paddingTop: '10px',
        marginBottom: '14px',
        display: 'flex',
        flexDirection: 'column',
        gap: '8px'
      }}>
        <div style={{ fontSize: '10px', color: '#22d3ee', fontWeight: 'bold', fontFamily: 'monospace' }}>
          ⚙️ 卡尔曼平滑响应与系统噪声微调 (Kalman Tuning Panel)
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '12px' }}>
          {/* 过程噪声 Q */}
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.6)' }}>
              <span>过程噪声协方差 Q (Process):</span>
              <span style={{ color: '#22d3ee', fontWeight: 'bold' }}>{qNoise.toFixed(3)}</span>
            </div>
            <input
              type="range"
              min="0.001"
              max="0.2"
              step="0.001"
              value={qNoise}
              onChange={(e) => setQNoise(parseFloat(e.target.value))}
              style={{ width: '100%', accentColor: '#22d3ee' }}
            />
            <div style={{ fontSize: '8px', color: 'rgba(255,255,255,0.3)', marginTop: '2px' }}>
              💡 值越小物理惯性外推越丝滑；值越大模型越容易追踪人工微调的跃变。
            </div>
          </div>

          {/* 测量阻尼 R */}
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.6)' }}>
              <span>测量阻尼因子 R (Sensor):</span>
              <span style={{ color: '#eab308', fontWeight: 'bold' }}>{rNoise.toFixed(2)}</span>
            </div>
            <input
              type="range"
              min="0.01"
              max="1.0"
              step="0.01"
              value={rNoise}
              onChange={(e) => setRNoise(parseFloat(e.target.value))}
              style={{ width: '100%', accentColor: '#eab308' }}
            />
            <div style={{ fontSize: '8px', color: 'rgba(255,255,255,0.3)', marginTop: '2px' }}>
              💡 值越大去抖动平滑能力越强；值越小对单帧轨迹微调抖动越敏感。
            </div>
          </div>
        </div>
      </div>

      {/* 执行外推按钮 */}
      <button
        onClick={handleTemporalExtrapolate}
        disabled={isExtrapolating}
        style={{
          width: '100%',
          padding: '8px',
          borderRadius: '8px',
          border: '1px solid ' + (modelType === 'ca' ? '#a855f7' : '#22d3ee'),
          background: isExtrapolating
            ? 'rgba(255,255,255,0.05)'
            : (modelType === 'ca' ? 'rgba(168, 85, 247, 0.12)' : 'rgba(34, 211, 238, 0.1)'),
          color: modelType === 'ca' ? '#e9d5ff' : '#22d3ee',
          fontSize: '11px',
          fontWeight: 'bold',
          cursor: isExtrapolating ? 'not-allowed' : 'pointer',
          boxShadow: '0 0 12px ' + (modelType === 'ca' ? 'rgba(168, 85, 247, 0.15)' : 'rgba(34, 211, 238, 0.15)'),
          transition: 'all 0.2s ease',
          fontFamily: 'Orbitron, sans-serif',
          letterSpacing: '0.5px'
        }}
      >
        {isExtrapolating
          ? 'RUNNING PHYSICAL FILTERING & SEQUENCING...'
          : `⚡ 运行 ${modelType.toUpperCase()} 自适应卡尔曼外推并持久化落盘`}
      </button>
    </div>
  );
}

export function SeqLockDiagnosticsHUD({ shmDiag }) {
  if (!shmDiag) return null;
  return (
    <div style={{
      marginTop: '12px',
      padding: '12px 15px',
      background: 'rgba(5, 7, 12, 0.95)',
      border: '1.5px solid rgba(16, 185, 129, 0.25)',
      borderRadius: '10px',
      boxShadow: '0 0 15px rgba(16, 185, 129, 0.08)'
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '11px', color: 'var(--accent-color)', letterSpacing: '0.5px', fontWeight: 'bold', borderBottom: '1px solid rgba(255,255,255,0.06)', paddingBottom: '5px', marginBottom: '8px', fontFamily: 'Orbitron, monospace' }}>
        <span>⚡ SEQLOCK CONCURRENT ENGINE HUD | 顺序锁排重诊断</span>
        <span style={{
          display: 'inline-block',
          width: '6px',
          height: '6px',
          borderRadius: '50%',
          backgroundColor: shmDiag.is_writing ? '#f59e0b' : 'var(--accent-color)',
          boxShadow: shmDiag.is_writing ? '0 0 8px #f59e0b' : '0 0 8px var(--accent-color)',
          transition: 'all 0.3s'
        }}></span>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '10px', fontSize: '10px', color: 'rgba(255,255,255,0.7)', fontFamily: 'monospace' }}>
        <div>
          <span style={{ color: 'rgba(255,255,255,0.4)' }}>共享区记录数: </span>
          <span style={{ color: '#fff', fontWeight: 'bold' }}>{shmDiag.total_count}</span> / {shmDiag.max_records}
        </div>
        <div>
          <span style={{ color: 'rgba(255,255,255,0.4)' }}>当前版本 Slot: </span>
          <span style={{ color: '#22d3ee', fontWeight: 'bold' }}>v{shmDiag.seq_version}</span>
        </div>
        <div>
          <span style={{ color: 'rgba(255,255,255,0.4)' }}>活跃 Workers: </span>
          <span style={{ color: '#a855f7', fontWeight: 'bold' }}>{shmDiag.active_workers} 进程</span>
        </div>
        <div>
          <span style={{ color: 'rgba(255,255,255,0.4)' }}>冲突碰撞几率: </span>
          <span style={{ color: shmDiag.conflict_rate_estimate > 1.0 ? '#ef4444' : '#fff' }}>{shmDiag.conflict_rate_estimate}%</span>
        </div>
      </div>

      {/* 共享 Ring Buffer 负荷条 */}
      <div style={{ marginTop: '8px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '3px' }}>
          <span>共享 Ring Buffer 容量负荷率</span>
          <span style={{ color: 'var(--accent-color)', fontWeight: 'bold' }}>{shmDiag.utilization_rate}%</span>
        </div>
        <div style={{ width: '100%', height: '4px', background: 'rgba(255,255,255,0.05)', borderRadius: '2px', overflow: 'hidden' }}>
          <div style={{ width: `${shmDiag.utilization_rate}%`, height: '100%', background: 'linear-gradient(90deg, var(--accent-color), #22d3ee)', borderRadius: '2px', transition: 'width 0.5s ease-out' }}></div>
        </div>
      </div>
    </div>
  );
}

export function LidarBBoxManualTuningPanel({
  boxPos,
  setBoxPos,
  boxSize,
  setBoxSize,
  boxYaw,
  setBoxYaw,
  kalmanModelType,
  setKalmanModelType,
  predictSteps,
  setPredictSteps,
  processNoiseQ,
  setProcessNoiseQ,
  measurementNoiseR,
  setMeasurementNoiseR,
  velocityLong,
  setVelocityLong,
  velocityLat,
  setVelocityLat,
  accelerationLong,
  setAccelerationLong,
  handleSave3DBox,
  runOrtWebFitting,
  ortLoading,
  ortLoaded,
  runDownstreamInference,
  modelLoading,
  showCalibPanel,
  setShowCalibPanel,
  showDownstreamPanel,
  predBox,
  iou3D,
  points,
  imageId,
  myUsername,
  sendBBoxMovement
}) {
  return (
    <div className="glass-panel" style={{
      width: '240px',
      padding: '15px',
      display: 'flex',
      flexDirection: 'column',
      gap: '15px',
      zIndex: 6,
      border: '1px solid var(--border-color)',
      boxShadow: 'var(--shadow-md)'
    }}>
      <span style={{ fontSize: '12px', fontWeight: 'bold', color: 'var(--text-primary)', borderBottom: '1px solid var(--border-color)', paddingBottom: '8px' }}>
        立体边界框三维微调
      </span>
      <div style={{ fontSize: '9px', color: 'var(--text-muted)', background: 'rgba(255,255,255,0.01)', padding: '6px 8px', borderRadius: '6px', border: '1px solid var(--border-color)', lineHeight: '1.3' }}>
        💡 <b>系统架构演进</b>：目前依靠 Canvas 2D/3D 混合投影。未来将平滑迁移至 Three.js / React Three Fiber 3D 渲染器，以支持完整的三维空间 Raycasting 鼠标碰撞拉伸。
      </div>

      {/* 中心位置 XYZ */}
      <div className="flex-column gap-5">
        <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>中心位置 X / Y / Z (m)</span>
        <div className="flex-row gap-5">
          <input
            type="number"
            step="0.05"
            value={boxPos.x.toFixed(2)}
            onChange={(e) => setBoxPos(p => ({ ...p, x: parseFloat(e.target.value) || 0 }))}
            className="input-field"
            style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
          />
          <input
            type="number"
            step="0.05"
            value={boxPos.y.toFixed(2)}
            onChange={(e) => setBoxPos(p => ({ ...p, y: parseFloat(e.target.value) || 0 }))}
            className="input-field"
            style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
          />
          <input
            type="number"
            step="0.05"
            value={boxPos.z.toFixed(2)}
            onChange={(e) => setBoxPos(p => ({ ...p, z: parseFloat(e.target.value) || 0 }))}
            className="input-field"
            style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
          />
        </div>
      </div>

      {/* 尺寸大小 W / L / H */}
      <div className="flex-column gap-5">
        <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>尺寸大小 宽 / 长 / 高 (m)</span>
        <div className="flex-row gap-5">
          <input
            type="number"
            step="0.1"
            min="0.1"
            value={boxSize.w.toFixed(1)}
            onChange={(e) => setBoxSize(s => ({ ...s, w: Math.max(0.1, parseFloat(e.target.value) || 1) }))}
            className="input-field"
            style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
          />
          <input
            type="number"
            step="0.1"
            min="0.1"
            value={boxSize.h.toFixed(1)}
            onChange={(e) => setBoxSize(s => ({ ...s, h: Math.max(0.1, parseFloat(e.target.value) || 1) }))}
            className="input-field"
            style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
          />
          <input
            type="number"
            step="0.1"
            min="0.1"
            value={boxSize.d.toFixed(1)}
            onChange={(e) => setBoxSize(s => ({ ...s, d: Math.max(0.1, parseFloat(e.target.value) || 1) }))}
            className="input-field"
            style={{ width: '30%', padding: '4px', fontSize: '11px', textAlign: 'center' }}
          />
        </div>
      </div>

      {/* 偏航角 Yaw */}
      <div className="flex-column gap-5">
        <div className="flex-row justify-between">
          <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>车辆主偏航角 Yaw</span>
          <span style={{ fontSize: '11px', color: '#a855f7', fontFamily: 'monospace' }}>{(boxYaw * (180 / Math.PI)).toFixed(0)}°</span>
        </div>
        <input
          type="range"
          min="-3.14"
          max="3.14"
          step="0.05"
          value={boxYaw}
          onChange={(e) => setBoxYaw(parseFloat(e.target.value))}
          className="range-slider"
        />
      </div>

      {/* CTRV 状态预测与时序外推轨迹控制器 */}
      <div style={{
        borderTop: '1px dashed rgba(255,255,255,0.08)',
        paddingTop: '12px',
        display: 'flex',
        flexDirection: 'column',
        gap: '12px'
      }}>
        <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#d946ef', display: 'flex', alignItems: 'center', gap: '6px' }}>
          <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#d946ef', display: 'inline-block', boxShadow: '0 0 6px #d946ef' }} />
          CTRV 卡尔曼状态轨迹控制器
        </span>

        {/* 模型选择 */}
        <div className="flex-row gap-5 justify-between align-center" style={{ fontSize: '10px' }}>
          <span style={{ color: 'rgba(255,255,255,0.5)' }}>卡尔曼运动模型:</span>
          <div className="tab-select-container" style={{ margin: 0, height: '20px' }}>
            <button
              type="button"
              onClick={() => setKalmanModelType('ca')}
              className={`tab-select-btn ${kalmanModelType === 'ca' ? 'active' : ''}`}
              style={{ padding: '0 8px', fontSize: '9px', height: '18px' }}
            >
              恒加速 (CA)
            </button>
            <button
              type="button"
              onClick={() => setKalmanModelType('ctrv')}
              className={`tab-select-btn ${kalmanModelType === 'ctrv' ? 'active' : ''}`}
              style={{ padding: '0 8px', fontSize: '9px', height: '18px' }}
            >
              恒速度 (CTRV)
            </button>
          </div>
        </div>

        {/* 预测步数 N */}
        <div className="flex-column gap-4">
          <div className="flex-row justify-between" style={{ fontSize: '9px' }}>
            <span style={{ color: 'rgba(255,255,255,0.5)' }}>未来预测步数 (Steps N):</span>
            <span style={{ color: '#d946ef', fontFamily: 'monospace', fontWeight: 'bold' }}>{predictSteps} 帧</span>
          </div>
          <input
            type="range"
            min="2"
            max="15"
            step="1"
            value={predictSteps}
            onChange={(e) => setPredictSteps(parseInt(e.target.value))}
            className="range-slider"
            style={{ height: '3px' }}
          />
        </div>

        {/* 过程噪声 Q */}
        <div className="flex-column gap-4">
          <div className="flex-row justify-between" style={{ fontSize: '9px' }}>
            <span style={{ color: 'rgba(255,255,255,0.5)' }}>过程噪声 (Cov Q):</span>
            <span style={{ color: '#00f6ff', fontFamily: 'monospace', fontWeight: 'bold' }}>{processNoiseQ.toFixed(2)}</span>
          </div>
          <input
            type="range"
            min="0.01"
            max="0.50"
            step="0.01"
            value={processNoiseQ}
            onChange={(e) => setProcessNoiseQ(parseFloat(e.target.value))}
            className="range-slider"
            style={{ height: '3px' }}
          />
        </div>

        {/* 测量噪声 R */}
        <div className="flex-column gap-4">
          <div className="flex-row justify-between" style={{ fontSize: '9px' }}>
            <span style={{ color: 'rgba(255,255,255,0.5)' }}>测量噪声 (Cov R):</span>
            <span style={{ color: '#ffd700', fontFamily: 'monospace', fontWeight: 'bold' }}>{measurementNoiseR.toFixed(2)}</span>
          </div>
          <input
            type="range"
            min="0.01"
            max="1.00"
            step="0.01"
            value={measurementNoiseR}
            onChange={(e) => setMeasurementNoiseR(parseFloat(e.target.value))}
            className="range-slider"
            style={{ height: '3px' }}
          />
        </div>

        {/* 纵向速度和加速度 */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
          <div className="flex-column gap-4">
            <span style={{ fontSize: '9px', color: 'rgba(255,255,255,0.5)' }}>纵向速 v_lon (m/s)</span>
            <input
              type="number"
              step="0.1"
              value={velocityLong}
              onChange={(e) => setVelocityLong(parseFloat(e.target.value) || 0)}
              className="input-field"
              style={{ padding: '3px', fontSize: '9px', textAlign: 'center' }}
            />
          </div>
          {kalmanModelType === 'ca' ? (
            <div className="flex-column gap-4">
              <span style={{ fontSize: '9px', color: 'rgba(255,255,255,0.5)' }}>纵加 a_lon (m/s²)</span>
              <input
                type="number"
                step="0.1"
                value={accelerationLong}
                onChange={(e) => setAccelerationLong(parseFloat(e.target.value) || 0)}
                className="input-field"
                style={{ padding: '3px', fontSize: '9px', textAlign: 'center' }}
              />
            </div>
          ) : (
            <div className="flex-column gap-4">
              <span style={{ fontSize: '9px', color: 'rgba(255,255,255,0.5)' }}>侧向速 v_lat (m/s)</span>
              <input
                type="number"
                step="0.1"
                value={velocityLat}
                onChange={(e) => setVelocityLat(parseFloat(e.target.value) || 0)}
                className="input-field"
                style={{ padding: '3px', fontSize: '9px', textAlign: 'center' }}
              />
            </div>
          )}
        </div>
      </div>

      {/* 控制选项 */}
      <div className="flex-column gap-10" style={{ marginTop: '5px' }}>
        <button
          onClick={handleSave3DBox}
          className="btn-primary"
          style={{ padding: '8px 12px', fontSize: '12px', width: '100%', gap: '6px' }}
        >
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
            <path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2zM17 21v-8H7v8M7 3v5h8"/>
          </svg>
          保存 3D 标注框
        </button>

        <button
          onClick={() => runOrtWebFitting({ points, boxPos, boxSize, boxYaw, setBoxPos, setBoxSize, setBoxYaw, imageId, myUsername, sendBBoxMovement })}
          disabled={ortLoading || !ortLoaded}
          className="btn-secondary"
          style={{
            padding: '8px 12px',
            fontSize: '12px',
            width: '100%',
            borderColor: 'rgba(217, 70, 239, 0.4)',
            color: '#d946ef',
            background: 'rgba(217, 70, 239, 0.05)',
            cursor: (ortLoading || !ortLoaded) ? 'not-allowed' : 'pointer',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '6px'
          }}
        >
          {ortLoading ? "⏳ ORT-Web 加载中..." : "⚡ ORT-Web 端侧极速拟合"}
        </button>

        <button
          onClick={runDownstreamInference}
          disabled={modelLoading}
          className="btn-secondary"
          style={{ padding: '8px 12px', fontSize: '12px', width: '100%', borderColor: 'rgba(239, 68, 68, 0.4)', color: '#ef4444', background: 'rgba(239, 68, 68, 0.05)', cursor: modelLoading ? 'not-allowed' : 'pointer' }}
        >
          {modelLoading ? "⚡ AI 推理计算中..." : "⚡ 下游模型推理比对"}
        </button>

        <button
          onClick={() => setShowCalibPanel(p => !p)}
          className="btn-secondary"
          style={{ padding: '8px 12px', fontSize: '12px', width: '100%' }}
        >
          {showCalibPanel ? "收起标定参数" : "🎯 相机标定调节"}
        </button>
      </div>

      {/* 🚀 DOWNSTREAM MODEL 3D EVALUATION 比对面板 */}
      {showDownstreamPanel && predBox && (
        <div style={{
          width: '100%',
          backgroundColor: 'rgba(239, 68, 68, 0.05)',
          border: '1.5px solid rgba(239, 68, 68, 0.3)',
          borderRadius: '12px',
          padding: '12px 15px',
          marginTop: '15px'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '11px', color: '#ef4444', fontWeight: 'bold', borderBottom: '1px solid rgba(255,255,255,0.06)', paddingBottom: '5px', marginBottom: '8px', fontFamily: 'Orbitron, monospace' }}>
            <span>🚀 下游感知模型三维评估与对比</span>
            <span style={{ fontSize: '9px', background: 'rgba(239, 68, 68, 0.2)', padding: '1px 5px', borderRadius: '3px' }}>PointPillars / ONNX</span>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '10px', fontSize: '10px', color: 'rgba(255,255,255,0.7)', fontFamily: 'monospace' }}>
            <div>
              <span style={{ color: 'rgba(255,255,255,0.4)' }}>真值 (标定框): </span>
              <span style={{ color: '#00f6ff' }}>[{boxPos.x.toFixed(2)}, {boxPos.y.toFixed(2)}, {boxPos.z.toFixed(2)}]</span>
            </div>
            <div>
              <span style={{ color: 'rgba(255,255,255,0.4)' }}>模型预测 (预测框): </span>
              <span style={{ color: '#ef4444' }}>[{predBox.box_pos.x.toFixed(2)}, {predBox.box_pos.y.toFixed(2)}, {predBox.box_pos.z.toFixed(2)}]</span>
            </div>
            <div>
              <span style={{ color: 'rgba(255,255,255,0.4)' }}>预测尺寸 (宽/长/高): </span>
              <span>{predBox.box_size.w.toFixed(2)}x{predBox.box_size.h.toFixed(2)}x{predBox.box_size.d.toFixed(2)}</span>
            </div>
            <div>
              <span style={{ color: 'rgba(255,255,255,0.4)' }}>偏航预测 (Yaw): </span>
              <span>{(predBox.box_yaw * 180 / Math.PI).toFixed(0)}°</span>
            </div>
          </div>

          {/* 3D IoU 发光大盘 */}
          <div style={{ marginTop: '10px', background: 'rgba(0, 0, 0, 0.4)', padding: '8px 10px', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.04)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.4)' }}>三维重合度 (3D IoU)</div>
              <div style={{ fontSize: '18px', fontWeight: 'bold', color: iou3D >= 0.5 ? 'var(--accent-color)' : '#f59e0b', fontFamily: 'Orbitron, monospace', textShadow: iou3D >= 0.5 ? '0 0 10px rgba(16, 185, 129, 0.4)' : '0 0 10px rgba(245, 158, 11, 0.4)' }}>
                {(iou3D * 100).toFixed(1)}%
              </div>
            </div>
            <div style={{ fontSize: '10px', color: iou3D >= 0.5 ? 'var(--accent-color)' : '#f59e0b', textAlign: 'right' }}>
              {iou3D >= 0.7 ? "💎 契合度极佳" : iou3D >= 0.5 ? "✓ 正常重叠" : "⚠️ 重合度偏低"}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export function LidarPointCloudFilterPanel({
  hideGround,
  setHideGround,
  colorMode,
  setColorMode,
  minIntensity,
  setMinIntensity,
  intensitySizeScale,
  setIntensitySizeScale,
  intensityBlend,
  setIntensityBlend,
  voxelSize,
  setVoxelSize,
  xMin,
  setXMin,
  xMax,
  setXMax
}) {
  return (
    <div className="glass-panel flex-row gap-20" style={{ width: '100%', padding: '15px', flexWrap: 'wrap', pointerEvents: 'auto' }}>
      {/* RANSAC 自动地面过滤 */}
      <div className="flex-column gap-8" style={{ flex: '1 1 200px' }}>
        <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#f3f4f6' }}>RANSAC 地面拟合算子</span>
        <div className="flex-row gap-10 align-center">
          <label className="switch-container" style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={hideGround}
              onChange={(e) => setHideGround(e.target.checked)}
              style={{ cursor: 'pointer' }}
            />
            <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.6)' }}>自动隐藏提取的参考地面</span>
          </label>
        </div>
        <span style={{ fontSize: '10px', color: 'rgba(255, 255, 255, 0.3)' }}>
          通过 RANSAC 算法进行平面几何分割，获取地面点云哈希并进行排除。
        </span>
      </div>

      {/* 渲染着色模式 */}
      <div className="flex-column gap-8" style={{ flex: '1 1 240px' }}>
        <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#f3f4f6' }}>冷光渲染着色模式</span>
        <div className="flex-row gap-5">
          <button
            onClick={() => setColorMode('depth')}
            className={colorMode === 'depth' ? 'btn-primary' : 'btn-secondary'}
            style={{ padding: '4px 8px', fontSize: '10px', height: '24px' }}
          >
            🌌 距离 (Depth)
          </button>
          <button
            onClick={() => setColorMode('height')}
            className={colorMode === 'height' ? 'btn-primary' : 'btn-secondary'}
            style={{ padding: '4px 8px', fontSize: '10px', height: '24px' }}
          >
            🌈 高度 (Height)
          </button>
          <button
            onClick={() => setColorMode('intensity')}
            className={colorMode === 'intensity' ? 'btn-primary' : 'btn-secondary'}
            style={{ padding: '4px 8px', fontSize: '10px', height: '24px' }}
          >
            ⚡ 强度 (Intensity)
          </button>
        </div>
        <span style={{ fontSize: '10px', color: 'rgba(255, 255, 255, 0.3)' }}>
          Depth 渲染蓝紫；Height 渲染高度；Intensity 依据反射率渐变。
        </span>
      </div>

      {/* 点云自适应反射率低通滤波 */}
      <div className="flex-column gap-8" style={{ flex: '1 1 200px' }}>
        <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#f3f4f6' }}>反射强度噪点低通滤波</span>
        <div className="flex-column gap-5">
          <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'flex', justifyContent: 'between' }}>
            最低过滤强度 (Min Intensity): <b style={{ color: '#d946ef' }}>{minIntensity.toFixed(2)}</b>
          </span>
          <input
            type="range"
            min="0.00"
            max="0.80"
            step="0.05"
            value={minIntensity}
            onChange={(e) => setMinIntensity(parseFloat(e.target.value))}
            className="range-slider"
          />
        </div>
        <div className="flex-column gap-5" style={{ marginTop: '6px' }}>
          <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'flex', justifyContent: 'between' }}>
            粒子强度对大小贡献度: <b style={{ color: '#d946ef' }}>{intensitySizeScale.toFixed(2)}</b>
          </span>
          <input
            type="range"
            min="0.00"
            max="2.00"
            step="0.10"
            value={intensitySizeScale}
            onChange={(e) => setIntensitySizeScale(parseFloat(e.target.value))}
            className="range-slider"
          />
        </div>
        <div className="flex-column gap-5" style={{ marginTop: '6px' }}>
          <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'flex', justifyContent: 'between' }}>
            强度色彩混合因子: <b style={{ color: '#d946ef' }}>{intensityBlend.toFixed(2)}</b>
          </span>
          <input
            type="range"
            min="0.00"
            max="1.00"
            step="0.05"
            value={intensityBlend}
            onChange={(e) => setIntensityBlend(parseFloat(e.target.value))}
            className="range-slider"
          />
        </div>
        <span style={{ fontSize: '10px', color: 'rgba(255, 255, 255, 0.3)', marginTop: '4px' }}>
          自适应粒子大小与色彩通道混合，滤除雨雪天气下的低反射率噪点（如粉尘或水雾），以提高几何标注精度。
        </span>
      </div>

      {/* 点云过滤算子控制 */}
      <div className="flex-column gap-8" style={{ flex: '2 1 350px' }}>
        <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#f3f4f6' }}>高并发 3D 直通滤波与体素压缩算子 (Voxel Filter)</span>
        <div className="flex-row gap-15">
          <div className="flex-column gap-5" style={{ flex: 1 }}>
            <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'flex', justifyContent: 'between' }}>
              体素网格大小 (Voxel Size): <b style={{ color: '#38bdf8' }}>{voxelSize}m</b>
            </span>
            <input
              type="range"
              min="0.02"
              max="0.20"
              step="0.01"
              value={voxelSize}
              onChange={(e) => setVoxelSize(parseFloat(e.target.value))}
              className="range-slider"
            />
          </div>
          <div className="flex-column gap-5" style={{ flex: 1 }}>
            <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'flex', justifyContent: 'between' }}>
              前向滤波 X 轴范围 (Range X): <b style={{ color: '#38bdf8' }}>[{xMin}, {xMax}]m</b>
            </span>
            <div className="flex-row gap-5 align-center">
              <input
                type="number"
                step="0.5"
                value={xMin}
                onChange={(e) => setXMin(parseFloat(e.target.value) || -4)}
                className="input-field"
                style={{ width: '45%', padding: '2px', fontSize: '9px', textAlign: 'center' }}
              />
              <span style={{ color: 'rgba(255,255,255,0.3)' }}>~</span>
              <input
                type="number"
                step="0.5"
                value={xMax}
                onChange={(e) => setXMax(parseFloat(e.target.value) || 4)}
                className="input-field"
                style={{ width: '45%', padding: '2px', fontSize: '9px', textAlign: 'center' }}
              />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
