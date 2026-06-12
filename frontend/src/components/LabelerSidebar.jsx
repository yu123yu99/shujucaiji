/**
 * 智能标注侧边栏组件
 * 遵循 SOLID 原则，将原臃肿的主组件左侧 AI 辅助及配置模块解耦出来，专职于标注任务参数的管理。
 */
export default function LabelerSidebar({
  modelSource,
  setModelSource,
  apiProvider,
  setApiProvider,
  modelPath,
  setModelPath,
  modelsList,
  backbone,
  setBackbone,
  handleAIPredict,
  aiLoading,
  selectedImage,
  taskType,
  setTaskType,
  setPolygonPoints,
  isSemiAuto,
  setIsSemiAuto,
  semiAutoMode,
  setSemiAutoMode,
  semiAutoClicks,
  setSemiAutoClicks,
  classLabel,
  setClassLabel,
  polygonPoints,
  isReadOnly,
  setShowConfigModal,
  loadApiSettings,
  filterTuningPanel
}) {
  return (
    <div className="double-bezel-outer">
      <div className="double-bezel-inner sidebar-panel">
        <div className="labeler-title-row">
          <h3 className="labeler-title">AI 辅助预标注</h3>
          <button
            type="button"
            onClick={() => { setShowConfigModal(true); loadApiSettings(); }}
            className="btn-secondary labeler-setup-key-btn"
          >
            ⚙️ 设置密钥
          </button>
        </div>

        <div className="flex-column gap-10">
          <label className="labeler-label-text">模型导入源</label>
          <select value={modelSource} onChange={(e) => setModelSource(e.target.value)} className="input-field labeler-select-field">
            <option value="api">市面多模态大模型 API</option>
            <option value="onnx">本地 ONNX 权重文件</option>
            <option value="pytorch">本地 PyTorch 权重文件 (.pth)</option>
          </select>
        </div>

        {modelSource === 'api' && (
          <div className="flex-column gap-10">
            <label className="labeler-label-text">大模型提供商</label>
            <select value={apiProvider} onChange={(e) => setApiProvider(e.target.value)} className="input-field labeler-select-field">
              <option value="openai">OpenAI (gpt-4o)</option>
              <option value="claude">Anthropic (claude-3-5-sonnet)</option>
              <option value="domestic">国内 DeepSeek 视觉模型</option>
            </select>
          </div>
        )}

        {(modelSource === 'onnx' || modelSource === 'pytorch') && (
          <div className="flex-column gap-10">
            <label className="labeler-label-text">选择本地权重</label>
            <select
              className="input-field labeler-select-field"
              value={modelPath}
              onChange={(e) => setModelPath(e.target.value)}
            >
              {modelsList
                .filter(m => modelSource === 'onnx' ? m.filename.endsWith('.onnx') : (m.filename.endsWith('.pth') || m.filename.endsWith('.pt')))
                .map((m, idx) => (
                  <option key={idx} value={m.local_path}>{m.filename} ({m.size_mb} MB)</option>
                ))
              }
              {modelsList.filter(m => modelSource === 'onnx' ? m.filename.endsWith('.onnx') : (m.filename.endsWith('.pth') || m.filename.endsWith('.pt'))).length === 0 && (
                <option value="">暂无适用权重，请先上传</option>
              )}
            </select>
          </div>
        )}

        {modelSource === 'pytorch' && (
          <div className="flex-column gap-10">
            <label className="labeler-label-text">网络结构骨架</label>
            <select value={backbone} onChange={(e) => setBackbone(e.target.value)} className="input-field labeler-select-field">
              <option value="resnet50">ResNet-50</option>
              <option value="resnet18">ResNet-18</option>
              <option value="mobilenet_v3">MobileNet V3</option>
            </select>
          </div>
        )}

        <button
          type="button"
          onClick={handleAIPredict}
          className="btn-premium-action"
          style={{ width: '100%', justifyContent: 'center' }}
          disabled={aiLoading || !selectedImage}
        >
          <span>{aiLoading ? 'AI 计算中...' : '💡 一键 AI 预标注'}</span>
          <span className="btn-icon-circle">
            {aiLoading ? (
              <span className="spinner-container"></span>
            ) : (
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            )}
          </span>
        </button>

        {filterTuningPanel}

        <hr className="labeler-hr" />

        <h3 className="labeler-subtitle">任务类别设置</h3>
        <div className="tab-select-container">
          <button
            type="button"
            onClick={() => { setTaskType('classification'); setPolygonPoints([]); }}
            className={`tab-select-btn ${taskType === 'classification' ? 'active' : ''} labeler-sub-tab-btn`}
          >
            分类
          </button>
          <button
            type="button"
            onClick={() => { setTaskType('detection'); setPolygonPoints([]); }}
            className={`tab-select-btn ${taskType === 'detection' ? 'active' : ''} labeler-sub-tab-btn`}
          >
            检测
          </button>
          <button
            type="button"
            onClick={() => { setTaskType('segmentation'); setPolygonPoints([]); }}
            className={`tab-select-btn ${taskType === 'segmentation' ? 'active' : ''} labeler-sub-tab-btn`}
          >
            分割
          </button>
          <button
            type="button"
            onClick={() => { setTaskType('3d_lidar'); setPolygonPoints([]); }}
            className={`tab-select-btn ${taskType === '3d_lidar' ? 'active' : ''} labeler-sub-tab-btn`}
          >
            3D LIDAR
          </button>
        </div>

        {taskType === 'classification' && (
          <div className="labeler-input-group">
            <label className="labeler-label-text">输入分类标签</label>
            <input
              type="text"
              className="input-field labeler-input-field"
              value={classLabel}
              placeholder="例如: cat"
              onChange={(e) => setClassLabel(e.target.value)}
              disabled={isReadOnly}
            />
          </div>
        )}

        {taskType === 'detection' && (
          <div className="labeler-instruction-text">
            🖱️ 矩形框标定：在右侧图像上拖拽鼠标以绘制检测框。
          </div>
        )}

        {taskType === 'segmentation' && (
          <div className="flex-column gap-10 labeler-instruction-text">
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '6px 0', borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
              <span style={{ fontSize: '11px', fontWeight: 'bold', color: 'var(--accent-color)' }}>半自动辅助标注 (GrabCut)</span>
              <input
                type="checkbox"
                checked={isSemiAuto}
                onChange={(e) => {
                  setIsSemiAuto(e.target.checked);
                  setPolygonPoints([]);
                  setSemiAutoClicks([]);
                }}
                style={{ cursor: 'pointer' }}
              />
            </div>

            {isSemiAuto ? (
              <div className="flex-column gap-8" style={{ background: 'rgba(255,255,255,0.02)', padding: '8px', borderRadius: '4px', border: '1px solid rgba(16, 185, 129, 0.15)' }}>
                <div style={{ display: 'flex', gap: '6px' }}>
                  <button
                    type="button"
                    onClick={() => { setSemiAutoMode('bbox'); setPolygonPoints([]); setSemiAutoClicks([]); }}
                    className={`tab-select-btn ${semiAutoMode === 'bbox' ? 'active' : ''}`}
                    style={{ flex: 1, padding: '3px', fontSize: '10px', height: '22px' }}
                  >
                    BBox 框选
                  </button>
                  <button
                    type="button"
                    onClick={() => { setSemiAutoMode('clicks'); setPolygonPoints([]); setSemiAutoClicks([]); }}
                    className={`tab-select-btn ${semiAutoMode === 'clicks' ? 'active' : ''}`}
                    style={{ flex: 1, padding: '3px', fontSize: '10px', height: '22px' }}
                  >
                    魔棒点击
                  </button>
                </div>
                <span style={{ fontSize: '10px', color: '#94a3b8', lineHeight: '1.4', display: 'block' }}>
                  {semiAutoMode === 'bbox'
                    ? '🖱️ 框选：鼠标在右侧图像上拉框包裹目标物体，后端自动提取轮廓。'
                    : '🖱️ 魔棒：左键点击物体内部添加绿色前景点，Ctrl/Shift+左键添加红色背景点。'}
                </span>
                {semiAutoClicks.length > 0 && (
                  <button
                    type="button"
                    onClick={() => { setSemiAutoClicks([]); setPolygonPoints([]); }}
                    className="btn-secondary"
                    style={{ width: '100%', fontSize: '10px', padding: '2px 0', height: '20px' }}
                  >
                    重置点击种子点
                  </button>
                )}
              </div>
            ) : (
              <span>🖱️ 多边形勾勒：在右侧连续左击连线，按 <b>Enter</b> 闭合，支持 Ctrl+Z 撤销。</span>
            )}

            {polygonPoints.length > 0 && (
              <div className="labeler-seg-action-row">
                <button
                  type="button"
                  onClick={() => {
                    setPolygonPoints(prev => prev.slice(0, -1));
                    if (isSemiAuto && semiAutoClicks.length > 0) {
                      setSemiAutoClicks(prev => prev.slice(0, -1));
                    }
                  }}
                  className="btn-secondary labeler-seg-action-btn"
                >
                  撤销顶点
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setPolygonPoints([]);
                    setSemiAutoClicks([]);
                  }}
                  className="btn-secondary labeler-seg-clear-btn"
                >
                  全部清除
                </button>
              </div>
            )}
          </div>
        )}
        {taskType === '3d_lidar' && (
          <div className="labeler-instruction-text" style={{ marginTop: '15px' }}>
            <span>🛸 3D Lidar 雷达空间标注模块已预留开启。</span>
            <p style={{ marginTop: '8px', lineHeight: '1.4' }}>
              当前为 LiDAR 激光雷达点云 3D 标定视口。支持对立体 3D Bounding Box 的中心位置、高宽深尺寸以及偏航航向角 (Yaw) 进行多维度的精密交互微调。
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
