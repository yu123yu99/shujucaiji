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
          <span style={{ fontSize: '11px', color: '#d9b86c', fontFamily: 'monospace' }}>{(boxYaw * (180 / Math.PI)).toFixed(0)}°</span>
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
        <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#d9b86c', display: 'flex', alignItems: 'center', gap: '6px' }}>
          <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: '#d9b86c', display: 'inline-block', boxShadow: '0 0 6px #d9b86c' }} />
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
            <span style={{ color: '#d9b86c', fontFamily: 'monospace', fontWeight: 'bold' }}>{predictSteps} 帧</span>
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
            <span style={{ color: '#5eead4', fontFamily: 'monospace', fontWeight: 'bold' }}>{processNoiseQ.toFixed(2)}</span>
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
            borderColor: 'rgba(217, 184, 108, 0.4)',
            color: '#d9b86c',
            background: 'rgba(217, 184, 108, 0.05)',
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
              <span style={{ color: '#5eead4' }}>[{boxPos.x.toFixed(2)}, {boxPos.y.toFixed(2)}, {boxPos.z.toFixed(2)}]</span>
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
