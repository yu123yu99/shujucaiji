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
    <div className="glass-panel lidar-inspector-panel">
      <span className="lidar-inspector-title">
        3D BBox 参数
      </span>
      <div className="lidar-inspector-note">
        当前参数会实时驱动相机投影与点云框体。保存前可用地面吸附和 ORT 拟合微调结果。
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
      <div className="lidar-inspector-section">
        <span className="lidar-inspector-section-title">
          <span className="lidar-inspector-status-dot" />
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
          {ortLoading ? "ORT-Web 加载中..." : "ORT-Web 端侧拟合"}
        </button>

        <button
          onClick={runDownstreamInference}
          disabled={modelLoading}
          className="btn-secondary"
          style={{ padding: '8px 12px', fontSize: '12px', width: '100%', borderColor: 'rgba(239, 68, 68, 0.4)', color: '#ef4444', background: 'rgba(239, 68, 68, 0.05)', cursor: modelLoading ? 'not-allowed' : 'pointer' }}
        >
          {modelLoading ? "AI 推理计算中..." : "下游模型推理比对"}
        </button>

        <button
          onClick={() => setShowCalibPanel(p => !p)}
          className="btn-secondary"
          style={{ padding: '8px 12px', fontSize: '12px', width: '100%' }}
        >
          {showCalibPanel ? "收起标定参数" : "相机标定调节"}
        </button>
      </div>

      {/* 下游模型三维评估与对比面板 */}
      {showDownstreamPanel && predBox && (
        <div className="lidar-downstream-panel">
          <div className="lidar-downstream-header">
            <span>下游感知模型三维评估与对比</span>
            <span className="lidar-downstream-model-tag">PointPillars / ONNX</span>
          </div>

          <div className="lidar-downstream-grid">
            <div>
              <span className="lidar-downstream-label">真值 (标定框): </span>
              <span className="lidar-downstream-value is-teal">[{boxPos.x.toFixed(2)}, {boxPos.y.toFixed(2)}, {boxPos.z.toFixed(2)}]</span>
            </div>
            <div>
              <span className="lidar-downstream-label">模型预测 (预测框): </span>
              <span className="lidar-downstream-value is-danger">[{predBox.box_pos.x.toFixed(2)}, {predBox.box_pos.y.toFixed(2)}, {predBox.box_pos.z.toFixed(2)}]</span>
            </div>
            <div>
              <span className="lidar-downstream-label">预测尺寸 (宽/长/高): </span>
              <span>{predBox.box_size.w.toFixed(2)}x{predBox.box_size.h.toFixed(2)}x{predBox.box_size.d.toFixed(2)}</span>
            </div>
            <div>
              <span className="lidar-downstream-label">偏航预测 (Yaw): </span>
              <span>{(predBox.box_yaw * 180 / Math.PI).toFixed(0)}°</span>
            </div>
          </div>

          <div className="lidar-iou-card">
            <div>
              <div className="lidar-iou-label">三维重合度 (3D IoU)</div>
              <div className={`lidar-iou-value ${iou3D >= 0.5 ? 'is-good' : 'is-warn'}`}>
                {(iou3D * 100).toFixed(1)}%
              </div>
            </div>
            <div className={`lidar-iou-status ${iou3D >= 0.5 ? 'is-good' : 'is-warn'}`}>
              {iou3D >= 0.7 ? "契合度高" : iou3D >= 0.5 ? "正常重叠" : "重合度偏低"}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
