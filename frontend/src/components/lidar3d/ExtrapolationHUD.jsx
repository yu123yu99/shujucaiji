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
        color: '#8db7e8',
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
          backgroundColor: modelType === 'ca' ? '#d9b86c' : '#eab308',
          boxShadow: modelType === 'ca' ? '0 0 10px #d9b86c' : '0 0 10px #eab308'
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
              border: '1px solid ' + (modelType === 'ca' ? '#d9b86c' : 'rgba(255,255,255,0.1)'),
              background: modelType === 'ca' ? 'rgba(217, 184, 108, 0.15)' : 'transparent',
              color: modelType === 'ca' ? '#d8b4fe' : 'rgba(255,255,255,0.6)',
              transition: 'all 0.2s ease',
              boxShadow: modelType === 'ca' ? '0 0 10px rgba(217, 184, 108, 0.1)' : 'none'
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
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '10px', marginBottom: '12px', borderLeft: '2px solid #d9b86c', paddingLeft: '8px' }}>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '3px' }}>
              <span>纵向加速度 a_long:</span>
              <span style={{ color: '#d9b86c', fontWeight: 'bold' }}>{extrapolateALong.toFixed(2)} m/f²</span>
            </div>
            <input
              type="range"
              min="-2.0"
              max="2.0"
              step="0.05"
              value={extrapolateALong}
              onChange={(e) => setExtrapolateALong(parseFloat(e.target.value))}
              style={{ width: '100%', accentColor: '#d9b86c' }}
            />
          </div>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '3px' }}>
              <span>侧向加速度 a_lat:</span>
              <span style={{ color: '#d9b86c', fontWeight: 'bold' }}>{extrapolateALat.toFixed(2)} m/f²</span>
            </div>
            <input
              type="range"
              min="-2.0"
              max="2.0"
              step="0.05"
              value={extrapolateALat}
              onChange={(e) => setExtrapolateALat(parseFloat(e.target.value))}
              style={{ width: '100%', accentColor: '#d9b86c' }}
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
        <div style={{ fontSize: '10px', color: '#8db7e8', fontWeight: 'bold', fontFamily: 'monospace' }}>
          ⚙️ 卡尔曼平滑响应与系统噪声微调 (Kalman Tuning Panel)
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '12px' }}>
          {/* 过程噪声 Q */}
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.6)' }}>
              <span>过程噪声协方差 Q (Process):</span>
              <span style={{ color: '#8db7e8', fontWeight: 'bold' }}>{qNoise.toFixed(3)}</span>
            </div>
            <input
              type="range"
              min="0.001"
              max="0.2"
              step="0.001"
              value={qNoise}
              onChange={(e) => setQNoise(parseFloat(e.target.value))}
              style={{ width: '100%', accentColor: '#8db7e8' }}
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
          border: '1px solid ' + (modelType === 'ca' ? '#d9b86c' : '#8db7e8'),
          background: isExtrapolating
            ? 'rgba(255,255,255,0.05)'
            : (modelType === 'ca' ? 'rgba(217, 184, 108, 0.12)' : 'rgba(34, 211, 238, 0.1)'),
          color: modelType === 'ca' ? '#e9d5ff' : '#8db7e8',
          fontSize: '11px',
          fontWeight: 'bold',
          cursor: isExtrapolating ? 'not-allowed' : 'pointer',
          boxShadow: '0 0 12px ' + (modelType === 'ca' ? 'rgba(217, 184, 108, 0.15)' : 'rgba(34, 211, 238, 0.15)'),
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
