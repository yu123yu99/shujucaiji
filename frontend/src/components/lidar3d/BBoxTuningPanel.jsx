const positionControls = [
  { key: 'x', label: '中心 X', min: -5.0, max: 5.0, step: 0.02, tone: 'amber' },
  { key: 'y', label: '中心 Y', min: 1.0, max: 10.0, step: 0.05, tone: 'amber' },
  { key: 'z', label: '中心 Z', min: -2.0, max: 1.5, step: 0.02, tone: 'amber' }
];

const sizeControls = [
  { key: 'w', label: '宽度 W', min: 0.4, max: 3.0, step: 0.05, tone: 'teal' },
  { key: 'h', label: '高度 H', min: 0.5, max: 4.0, step: 0.05, tone: 'teal' },
  { key: 'd', label: '深度 D', min: 0.5, max: 6.0, step: 0.05, tone: 'teal' }
];

function BBoxRange({ label, value, displayValue, min, max, step, tone, onChange }) {
  return (
    <label className="lidar-bbox-range">
      <span className="lidar-bbox-range-header">
        <span>{label}</span>
        <span className={`lidar-bbox-range-value is-${tone}`}>{displayValue ?? `${value.toFixed(2)}m`}</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        className={`range-slider lidar-range-tone-${tone}`}
      />
    </label>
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
    <section className="lidar-bbox-tuning-panel">
      <div className="lidar-bbox-tuning-header">
        <div>
          <h4>3D BBox 快速微调</h4>
          <p>位置、尺寸与朝向会同步到相机投影和点云视图</p>
        </div>
        <span className="lidar-bbox-position-readout">
          X {boxPos.x.toFixed(2)} · Y {boxPos.y.toFixed(2)} · Z {boxPos.z.toFixed(2)}
        </span>
      </div>

      <div className="lidar-bbox-tuning-grid">
        <div className="lidar-bbox-tuning-group">
          <span className="lidar-bbox-group-title">中心位置</span>
          {positionControls.map(control => (
            <BBoxRange
              key={control.key}
              {...control}
              value={boxPos[control.key]}
              onChange={(value) => setBoxPos(prev => ({ ...prev, [control.key]: value }))}
            />
          ))}
        </div>

        <div className="lidar-bbox-tuning-group">
          <span className="lidar-bbox-group-title">空间尺寸</span>
          {sizeControls.map(control => (
            <BBoxRange
              key={control.key}
              {...control}
              value={boxSize[control.key]}
              onChange={(value) => setBoxSize(prev => ({ ...prev, [control.key]: value }))}
            />
          ))}
        </div>

        <div className="lidar-bbox-tuning-group">
          <span className="lidar-bbox-group-title">朝向</span>
          <BBoxRange
            label="偏航角 Yaw"
            value={boxYaw}
            displayValue={`${(boxYaw * 180 / Math.PI).toFixed(0)}°`}
            min={-3.14}
            max={3.14}
            step={0.02}
            tone="blue"
            onChange={setBoxYaw}
          />
          <p className="lidar-bbox-tuning-note">
            在相机投影视图中按住 Alt 并点击目标中心，可快速反投影重定位 3D 框。
          </p>
        </div>
      </div>
    </section>
  );
}
