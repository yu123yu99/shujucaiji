import ConsensusConflictResolver from './ConsensusConflictResolver';

/**
 * 标注资产侧边栏组件
 * 符合 SOLID 单一职责原则，将已标注资产展现与数据集一键打包导出逻辑合并封装，
 * 并通过 ConsensusConflictResolver 子组件进行多人共识冲突判定解耦。
 */
export default function AssetSidebar({
  taskType,
  classLabel,
  bboxes,
  setBboxes,
  showToast,
  handleExport,
  exportReadinessMap = {},
  exportReadinessLoading = false,
  exportReadinessError = '',
  onRefreshExportReadiness,
  minConfidence = 0.0,
  setMinConfidence,
  onClearLowConfAI,
  onAcceptAllAI,
  onEstimate3D,
  // 注入的共识处理 props
  consensusReport,
  consensusLoading,
  runConsensusCheck,
  showConsensusOverlay,
  setShowConsensusOverlay,
  onResolveConsensus
}) {
  const exportFormats = [
    { key: 'coco', label: 'COCO' },
    { key: 'yolo', label: 'YOLO' },
    { key: 'imagenet', label: 'ImageNet' },
    { key: 'llava', label: 'LLaVA多模态' },
    { key: 'sharegpt', label: 'ShareGPT多模态' },
    { key: 'webdataset', label: 'WebDataset' }
  ];

  const normalizeReadinessMessage = (message = '') => {
    const missingLabeledFiles = message.match(/(\d+)\s+labeled image file\(s\) are missing on disk\./i);
    if (missingLabeledFiles) {
      return `${missingLabeledFiles[1]} 个已标注图片文件在磁盘上缺失；仍可导出可用样本，但导出结果可能不完整。`;
    }
    return message;
  };

  const getReadinessState = (report) => {
    if (!report) return 'checking';
    if (!report.ready) return 'blocked';
    if (report.warnings?.length) return 'warning';
    return 'ready';
  };

  const getReadinessLabel = (report) => {
    const state = getReadinessState(report);
    if (state === 'ready') return '可导出';
    if (state === 'warning') return '可导出 · 有提醒';
    if (state === 'blocked') return '待准备';
    return '检查中';
  };

  const firstReadinessMessage = exportFormats
    .map(({ key }) => exportReadinessMap?.[key])
    .flatMap(report => report?.blockers?.length ? report.blockers : report?.warnings || [])
    .map(normalizeReadinessMessage)
    .find(Boolean);

  return (
    <div className={`double-bezel-outer labeler-asset-sidebar-shell ${taskType === '3d_lidar' ? 'is-3d' : ''}`}>
      <div className="double-bezel-inner sidebar-panel labeler-asset-sidebar-panel">
        <h3 className="labeler-title">已存标注资产</h3>

        {taskType !== 'classification' && bboxes.some(b => b.is_ai) && (
          <div className="confidence-filter-panel" style={{
            background: 'rgba(255,255,255,0.02)',
            border: '1px solid rgba(255,255,255,0.05)',
            borderRadius: '6px',
            padding: '10px',
            marginBottom: '10px',
            fontSize: '11px'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
              <span style={{ color: '#94a3b8' }}>置信度过滤阈值:</span>
              <span style={{ color: 'var(--accent-color)', fontWeight: 'bold', fontFamily: 'monospace' }}>{minConfidence.toFixed(2)}</span>
            </div>
            <input
              type="range"
              min="0.0"
              max="1.0"
              step="0.05"
              value={minConfidence}
              onChange={(e) => setMinConfidence(parseFloat(e.target.value))}
              style={{
                width: '100%',
                height: '4px',
                background: 'rgba(255,255,255,0.1)',
                outline: 'none',
                accentColor: 'var(--accent-color)',
                cursor: 'pointer',
                marginBottom: '10px'
              }}
            />
            <div style={{ display: 'flex', gap: '6px' }}>
              <button
                type="button"
                onClick={onClearLowConfAI}
                className="btn-secondary"
                style={{ flex: 1, padding: '4px', fontSize: '9px', height: '22px', border: '1px solid rgba(239, 68, 68, 0.3)', color: '#ef4444' }}
              >
                🗑️ 批量丢弃过滤框
              </button>
              <button
                type="button"
                onClick={onAcceptAllAI}
                className="btn-secondary"
                style={{ flex: 1, padding: '4px', fontSize: '9px', height: '22px', border: '1px solid rgba(16, 185, 129, 0.3)', color: 'var(--accent-color)' }}
              >
                ✓ 一键转为人工
              </button>
            </div>
          </div>
        )}

        <div className="labeler-assets-box">
          {taskType === 'classification' ? (
            classLabel ? (
              <div className="transition-item labeler-asset-class-item">
                类别: <span className="labeler-asset-class-value">{classLabel}</span>
              </div>
            ) : (
              <span className="labeler-asset-empty-text">
                本图暂无分类标注
              </span>
            )
          ) : (
            bboxes.length === 0 ? (
              <span className="labeler-asset-empty-text">
                画布上无任何标注框
              </span>
            ) : (
              bboxes.map((b, idx) => {
                const isFiltered = b.is_ai && b.confidence !== undefined && b.confidence < minConfidence;
                return (
                  <div
                    key={idx}
                    className={`transition-item labeler-asset-bbox-item ${b.is_ai ? 'is-ai' : 'is-manual'}`}
                    style={isFiltered ? { opacity: 0.35, filter: 'grayscale(60%)', borderStyle: 'dashed' } : {}}
                  >
                    <div className="labeler-asset-bbox-info">
                      <span className={`labeler-asset-bbox-label ${b.is_ai ? 'is-ai' : 'is-manual'}`}>
                        [{idx + 1}] {b.label}
                        {b.is_ai && b.confidence !== undefined && (
                          <span style={{
                            fontSize: '9px',
                            marginLeft: '6px',
                            background: 'rgba(239, 68, 68, 0.15)',
                            color: '#ef4444',
                            padding: '1px 4px',
                            borderRadius: '3px',
                            fontFamily: 'monospace'
                          }}>
                            {Math.round(b.confidence * 100)}%
                          </span>
                        )}
                      </span>
                      <span className="labeler-asset-bbox-coords">
                        {b.polygon ? `分割顶点: ${b.polygon.length}个` : `矩形坐标: [${b.box.map(n => n.toFixed(2)).join(', ')}]`}
                      </span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
                      {isFiltered && <span style={{ color: '#ef4444', fontSize: '9px' }}>已过滤</span>}
                      {!b.polygon && b.box && onEstimate3D && (
                        <button
                          type="button"
                          onClick={() => {
                            const nx = (b.box[1] + b.box[3]) / 2;
                            const ny = (b.box[0] + b.box[2]) / 2;
                            onEstimate3D(nx, ny, b.label);
                          }}
                          className="btn-secondary"
                          style={{
                            padding: '2px 6px',
                            fontSize: '9px',
                            height: '20px',
                            border: '1px solid rgba(34, 211, 238, 0.4)',
                            color: '#22d3ee',
                            borderRadius: '4px',
                            cursor: 'pointer',
                            background: 'rgba(34, 211, 238, 0.05)',
                            display: 'flex',
                            alignItems: 'center',
                            gap: '2px'
                          }}
                        >
                          3D 估计
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          setBboxes(bboxes.filter((_, i) => i !== idx));
                          showToast(`已移出标注项：${b.label}`, "info");
                        }}
                        className="labeler-asset-bbox-delete-btn"
                      >
                        删除
                      </button>
                    </div>
                  </div>
                );
              })
            )
          )}
        </div>

        {taskType !== 'classification' && (
          <ConsensusConflictResolver
            consensusReport={consensusReport}
            consensusLoading={consensusLoading}
            runConsensusCheck={runConsensusCheck}
            showConsensusOverlay={showConsensusOverlay}
            setShowConsensusOverlay={setShowConsensusOverlay}
            onResolveConsensus={onResolveConsensus}
          />
        )}

        <hr className="labeler-assets-hr" />

        {/* 平台数据集导出大盘 */}
        <h3 className="labeler-export-title">一键打包导出</h3>
        <p className="labeler-export-desc">
          将图库中全部“已标注”样本自动切分为训练集/验证集，并生成标准化标签文件导出。
        </p>

        <div className="labeler-export-readiness-panel" data-workflow-section="export_readiness">
          <div className="labeler-export-readiness-header">
            <span>导出预检</span>
            <button
              type="button"
              className="btn-secondary labeler-export-readiness-refresh"
              onClick={onRefreshExportReadiness}
              disabled={exportReadinessLoading}
            >
              {exportReadinessLoading ? '检查中' : '重新检查'}
            </button>
          </div>
          {exportReadinessError ? (
            <p className="labeler-export-readiness-message is-error">{exportReadinessError}</p>
          ) : firstReadinessMessage ? (
            <p className="labeler-export-readiness-message">{firstReadinessMessage}</p>
          ) : (
            <p className="labeler-export-readiness-message">当前图库已完成导出可用性检查。</p>
          )}
          <div className="labeler-export-readiness-grid">
            {exportFormats.map(({ key, label }) => {
              const report = exportReadinessMap?.[key];
              const readinessState = getReadinessState(report);
              return (
                <div
                  key={key}
                  className={`labeler-export-readiness-item is-${readinessState}`}
                >
                  <span>{label}</span>
                  <strong>{getReadinessLabel(report)}</strong>
                  <small>{report ? `${report.usable_images} 可用样本` : '检查中'}</small>
                </div>
              );
            })}
          </div>
        </div>

        <div className="flex-column gap-10">
          <button
            type="button"
            onClick={() => handleExport('coco')}
            disabled={exportReadinessMap?.coco && !exportReadinessMap.coco.ready}
            className="btn-premium-action labeler-export-btn"
          >
            <span>导出 COCO 实例分割</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
          <button
            type="button"
            onClick={() => handleExport('yolo')}
            disabled={exportReadinessMap?.yolo && !exportReadinessMap.yolo.ready}
            className="btn-premium-action labeler-export-btn"
          >
            <span>导出检测数据集（YOLO 格式）</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
          <button
            type="button"
            onClick={() => handleExport('imagenet')}
            disabled={exportReadinessMap?.imagenet && !exportReadinessMap.imagenet.ready}
            className="btn-premium-action labeler-export-btn"
          >
            <span>导出 ImageNet 分类集</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
          <button
            type="button"
            onClick={() => handleExport('llava')}
            disabled={exportReadinessMap?.llava && !exportReadinessMap.llava.ready}
            className="btn-premium-action labeler-export-btn"
          >
            <span>导出 LLaVA 多模态对话集</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
          <button
            type="button"
            onClick={() => handleExport('sharegpt')}
            disabled={exportReadinessMap?.sharegpt && !exportReadinessMap.sharegpt.ready}
            className="btn-premium-action labeler-export-btn"
          >
            <span>导出 ShareGPT 多模态对话集</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
          <button
            type="button"
            onClick={() => handleExport('webdataset')}
            disabled={exportReadinessMap?.webdataset && !exportReadinessMap.webdataset.ready}
            className="btn-premium-action labeler-export-btn"
          >
            <span>导出 WebDataset 训练集</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}
