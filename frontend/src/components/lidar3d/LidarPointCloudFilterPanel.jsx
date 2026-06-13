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
            最低过滤强度 (Min Intensity): <b style={{ color: '#d9b86c' }}>{minIntensity.toFixed(2)}</b>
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
            粒子强度对大小贡献度: <b style={{ color: '#d9b86c' }}>{intensitySizeScale.toFixed(2)}</b>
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
            强度色彩混合因子: <b style={{ color: '#d9b86c' }}>{intensityBlend.toFixed(2)}</b>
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
              体素网格大小 (Voxel Size): <b style={{ color: '#8db7e8' }}>{voxelSize}m</b>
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
              前向滤波 X 轴范围 (Range X): <b style={{ color: '#8db7e8' }}>[{xMin}, {xMax}]m</b>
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
