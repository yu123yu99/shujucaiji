import {
  findLidarPresetKeyBySize,
  getLidarPresetByKey,
  LIDAR_3D_CUSTOM_PRESET_KEY,
  LIDAR_3D_SIZE_PRESETS
} from '../config/lidarAnnotationPresets';
import { ANNOTATION_TASKS, getAnnotationTaskConfig, TASK_TYPE } from '../config/annotationTasks';

/**
 * 智能标注侧边栏组件
 * 遵循 SOLID 原则，将原臃肿的主组件左侧 AI 辅助及配置模块解耦出来，专职于标注任务参数的管理。
 */
export default function LabelerSidebar({
  captionText,
  setCaptionText,
  vqaList,
  setVqaList,
  handleSaveVlm,
  handleAiVlmPrelabel,
  vlmLoading,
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
  activeBoxLabel,
  setActiveBoxLabel,
  boxSize,
  setBoxSize,
  polygonPoints,
  isReadOnly,
  setShowConfigModal,
  loadApiSettings,
  filterTuningPanel,
  footerContent = null
}) {
  const selectedImageName = selectedImage?.filename || selectedImage?.name || '';
  const selectedImageLabel = selectedImageName.length > 24
    ? `${selectedImageName.slice(0, 21)}...`
    : selectedImageName;
  const classificationTask = getAnnotationTaskConfig(TASK_TYPE.CLASSIFICATION);
  const detectionTask = getAnnotationTaskConfig(TASK_TYPE.DETECTION);
  const lidarTask = getAnnotationTaskConfig(TASK_TYPE.LIDAR_3D);
  const selected3DPresetKey = findLidarPresetKeyBySize(boxSize);
  const handle3DPresetChange = (event) => {
    const preset = getLidarPresetByKey(event.target.value);
    if (!preset) return;

    setBoxSize({ ...preset.size });
    if (!String(activeBoxLabel || '').trim()) {
      setActiveBoxLabel(preset.key);
    }
  };

  return (
    <div className={`double-bezel-outer labeler-sidebar-shell ${taskType === '3d_lidar' ? 'is-3d' : ''}`}>
      <div className="double-bezel-inner sidebar-panel labeler-sidebar-panel">
        <section className="labeler-ai-panel">
          <div className="labeler-ai-header">
            <div>
              <h3 className="labeler-title">AI 预标注</h3>
              <p className="labeler-ai-subtitle">选择图片后生成标注初稿</p>
            </div>
          </div>

          <div className={`labeler-ai-status-row ${selectedImage ? 'is-ready' : 'is-idle'}`}>
            <span className="labeler-ai-status-dot" />
            <div className="labeler-ai-status-copy">
              <span className="labeler-ai-status-title">
                {selectedImage ? '当前图片已就绪' : '等待选择图片'}
              </span>
              <span className="labeler-ai-status-detail">
                {selectedImage ? selectedImageLabel : '先从图库选择一张图片，再运行 AI 预标注'}
              </span>
            </div>
          </div>

          <button
            type="button"
            onClick={handleAIPredict}
            className={`btn-premium-action labeler-ai-primary-btn ${!selectedImage ? 'is-disabled' : ''}`}
            disabled={aiLoading || !selectedImage}
          >
            <span>{aiLoading ? 'AI 计算中...' : selectedImage ? '运行 AI 预标注' : '先选择图片'}</span>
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

          {!selectedImage && (
            <div className="labeler-ai-disabled-note">
              未选中图片时不会触发模型调用。
            </div>
          )}

          <details className="labeler-ai-settings-card">
            <summary>
              <span>模型与密钥设置</span>
              <span className="labeler-ai-settings-current">
                {modelSource === 'api' ? 'API' : modelSource.toUpperCase()}
              </span>
            </summary>

            <div className="labeler-ai-settings-body">
              <button
                type="button"
                onClick={() => { setShowConfigModal(true); loadApiSettings(); }}
                className="btn-secondary labeler-setup-key-btn"
              >
                设置密钥
              </button>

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
            </div>
          </details>
        </section>

        <div className="labeler-filter-section">
          {filterTuningPanel}
        </div>

        <hr className="labeler-hr" />

        <h3 className="labeler-subtitle">任务类别设置</h3>
        <div className="tab-select-container">
          {ANNOTATION_TASKS.map((task) => (
            <button
              key={task.value}
              type="button"
              onClick={() => { setTaskType(task.value); setPolygonPoints([]); }}
              className={`tab-select-btn ${taskType === task.value ? 'active' : ''} labeler-sub-tab-btn`}
            >
              {task.shortLabel}
            </button>
          ))}
        </div>

        {taskType === TASK_TYPE.CLASSIFICATION && (
          <div className="labeler-input-group">
            <label className="labeler-label-text">{classificationTask.labelInputLabel}</label>
            <input
              type="text"
              className="input-field labeler-input-field"
              value={classLabel}
              placeholder={classificationTask.labelPlaceholder}
              onChange={(e) => setClassLabel(e.target.value)}
              disabled={isReadOnly}
            />
          </div>
        )}

        {taskType === TASK_TYPE.DETECTION && (
          <div className="labeler-instruction-text">
            {detectionTask.sidebarInstruction}
          </div>
        )}

        {taskType === TASK_TYPE.SEGMENTATION && (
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
                    ? '框选：鼠标在右侧图像上拉框包裹目标物体，后端自动提取轮廓。'
                    : '魔棒：左键点击物体内部添加绿色前景点，Ctrl/Shift+左键添加红色背景点。'}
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
              <span>多边形勾勒：在右侧连续左击连线，按 <b>Enter</b> 闭合，支持 Ctrl+Z 撤销。</span>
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
        {taskType === TASK_TYPE.LIDAR_3D && (
          <div className="labeler-3d-class-panel">
            <div className="labeler-input-group">
              <label className="labeler-label-text">{lidarTask.labelInputLabel}</label>
              <input
                type="text"
                className="input-field labeler-input-field"
                value={activeBoxLabel}
                placeholder={lidarTask.labelPlaceholder}
                onChange={(e) => setActiveBoxLabel(e.target.value)}
                disabled={isReadOnly}
              />
            </div>

            <div className="labeler-input-group">
              <label className="labeler-label-text">3D 尺寸预设</label>
              <select
                value={selected3DPresetKey}
                onChange={handle3DPresetChange}
                className="input-field labeler-select-field"
                disabled={isReadOnly}
              >
                {selected3DPresetKey === LIDAR_3D_CUSTOM_PRESET_KEY && (
                  <option value={LIDAR_3D_CUSTOM_PRESET_KEY}>当前自定义尺寸</option>
                )}
                {LIDAR_3D_SIZE_PRESETS.map((preset) => (
                  <option key={preset.key} value={preset.key}>
                    {preset.label}
                  </option>
                ))}
              </select>
              <span className="labeler-ai-disabled-note">
                预设只影响 3D BBox 初始尺寸，保存标签仍以输入框为准。
              </span>
            </div>
          </div>
        )}

        {taskType === TASK_TYPE.LIDAR_3D && (
          <div className="labeler-instruction-text labeler-3d-help-copy">
            <span>3D LiDAR 点云联合标注已开启</span>
            <p>
              在中央工作区完成相机投影对齐、点云框体微调和保存。重点关注中心位置、宽高深和偏航角的连续调整。
            </p>
          </div>
        )}

        {/* 多模态文本标注与精修 (VLM) */}
        {selectedImage && (
          <section className="labeler-vlm-panel" style={{ marginTop: '20px', paddingTop: '15px', borderTop: '1px solid rgba(255,255,255,0.06)' }}>
            <h3 className="labeler-subtitle" style={{ marginTop: 0, color: 'var(--accent-color)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span>多模态 Caption & VQA</span>
              {vlmLoading && <span className="spinner-container" style={{ width: '12px', height: '12px' }}></span>}
            </h3>

            <div className="flex-column gap-10">
              {/* Caption 编辑 */}
              <div className="flex-column gap-5">
                <div className="flex-row justify-between align-center">
                  <label className="labeler-label-text">图像详细描述 (Caption)</label>
                  <button
                    type="button"
                    onClick={() => handleAiVlmPrelabel('caption')}
                    disabled={vlmLoading || isReadOnly}
                    className="btn-secondary"
                    style={{ fontSize: '9px', height: '18px', padding: '0 6px', display: 'flex', alignItems: 'center' }}
                  >
                    AI 自动生成
                  </button>
                </div>
                <textarea
                  className="input-field"
                  style={{
                    fontSize: '11px',
                    minHeight: '60px',
                    padding: '6px',
                    background: '#0e121a',
                    border: '1px solid rgba(255,255,255,0.08)',
                    color: '#fff',
                    resize: 'vertical',
                    fontFamily: 'sans-serif',
                    lineHeight: '1.4'
                  }}
                  placeholder="请输入对图片的详细描述，或者点击 AI 自动生成..."
                  value={captionText}
                  onChange={(e) => setCaptionText(e.target.value)}
                  disabled={isReadOnly}
                />
              </div>

              {/* VQA 问答对编辑 */}
              <div className="flex-column gap-8" style={{ borderTop: '1px solid rgba(255,255,255,0.03)', paddingTop: '8px', marginTop: '5px' }}>
                <div className="flex-row justify-between align-center">
                  <label className="labeler-label-text">视觉问答对 (VQA) [{vqaList.length}]</label>
                  <button
                    type="button"
                    onClick={() => {
                      const question = prompt("请输入您想向大模型提问的问题(留空将使用通用问题):");
                      if (question !== null) {
                        handleAiVlmPrelabel('vqa', question.trim() || null);
                      }
                    }}
                    disabled={vlmLoading || isReadOnly}
                    className="btn-secondary"
                    style={{ fontSize: '9px', height: '18px', padding: '0 6px', display: 'flex', alignItems: 'center' }}
                  >
                    + AI 提问
                  </button>
                </div>

                <div className="flex-column gap-6 overflow-auto" style={{ maxHeight: '150px' }}>
                  {vqaList.map((item, idx) => (
                    <div key={idx} className="flex-column gap-4" style={{ background: 'rgba(255,255,255,0.02)', padding: '6px', borderRadius: '4px', border: '1px solid rgba(255,255,255,0.04)' }}>
                      <div className="flex-row justify-between align-center">
                        <span style={{ fontSize: '10px', color: 'var(--accent-color)', fontWeight: 'bold' }}>Q: {item.question}</span>
                        <button
                          type="button"
                          onClick={() => {
                            setVqaList(prev => prev.filter((_, i) => i !== idx));
                          }}
                          className="processor-pipeline-remove-btn"
                          style={{ fontSize: '9px', padding: 0, color: 'var(--danger)', background: 'transparent', border: 'none', cursor: 'pointer' }}
                          title="删除此问答对"
                        >
                          删除
                        </button>
                      </div>
                      <textarea
                        className="input-field"
                        style={{
                          fontSize: '11px',
                          minHeight: '36px',
                          padding: '4px',
                          background: '#0a0d14',
                          border: '1px solid rgba(255,255,255,0.05)',
                          color: '#e2e8f0',
                          resize: 'vertical'
                        }}
                        placeholder="请输入回答..."
                        value={item.answer}
                        onChange={(e) => {
                          const val = e.target.value;
                          setVqaList(prev => prev.map((v, i) => i === idx ? { ...v, answer: val } : v));
                        }}
                        disabled={isReadOnly}
                      />
                    </div>
                  ))}
                  {vqaList.length === 0 && (
                    <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', textAlign: 'center', display: 'block', padding: '10px 0' }}>
                      暂无 VQA 问答对，请点击“+ AI 提问”生成
                    </span>
                  )}
                </div>
              </div>

              {/* 保存多模态标注 */}
              <button
                type="button"
                onClick={handleSaveVlm}
                className="btn-premium-action"
                style={{ width: '100%', height: '28px', justifyContent: 'center', fontSize: '11px', display: 'flex', alignItems: 'center', marginTop: '5px' }}
                disabled={vlmLoading || isReadOnly}
              >
                <span>保存多模态标注 (Caption/VQA)</span>
              </button>
            </div>
          </section>
        )}
        {footerContent && (
          <div className="labeler-sidebar-footer-content">
            {footerContent}
          </div>
        )}
      </div>
    </div>
  );
}
