/**
 * ConsensusConflictResolver 组件
 * 多人标注冲突比对大盘与冲突一键仲裁弹窗。
 * 从 AssetSidebar.jsx 中解耦，实现 SOLID 原则的单一职责（SRP）与模块化。
 */
export default function ConsensusConflictResolver({
  consensusReport,
  consensusLoading,
  runConsensusCheck,
  showConsensusOverlay,
  setShowConsensusOverlay,
  onResolveConsensus
}) {
  return (
    <>
      <hr className="labeler-assets-hr" />
      <h3 className="labeler-export-title" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <span>👥 多人共识审查</span>
        <button
          type="button"
          onClick={runConsensusCheck}
          disabled={consensusLoading}
          className="btn-secondary"
          style={{ padding: '2px 8px', fontSize: '10px', height: '20px', border: '1px solid rgba(16, 185, 129, 0.4)', color: 'var(--accent-color)' }}
        >
          {consensusLoading ? '计算中...' : '⚡ 运行比对'}
        </button>
      </h3>

      {consensusReport && (
        <div className="consensus-report-panel" style={{
          background: 'rgba(255,255,255,0.02)',
          border: '1px solid rgba(255,255,255,0.05)',
          borderRadius: '6px',
          padding: '10px',
          fontSize: '11px',
          marginTop: '8px',
          marginBottom: '10px'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '6px' }}>
            <span>共识评分 (平均 IoU):</span>
            <span style={{
              fontWeight: 'bold',
              color: consensusReport.consensus_score >= consensusReport.threshold_configured ? 'var(--accent-color)' : '#ef4444'
            }}>
              {Math.round(consensusReport.consensus_score * 100)}%
            </span>
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '6px' }}>
            <span>对比版本:</span>
            <span style={{ color: '#94a3b8' }}>V{consensusReport.v1_version} vs V{consensusReport.v2_version}</span>
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
            <span>显示共识叠加图层:</span>
            <input
              type="checkbox"
              checked={showConsensusOverlay}
              onChange={(e) => setShowConsensusOverlay(e.target.checked)}
              style={{ accentColor: 'var(--accent-color)', cursor: 'pointer' }}
            />
          </div>

          {/* 差异矩阵表格 */}
          {consensusReport.diff_matrix && consensusReport.diff_matrix.length > 0 && (
            <div style={{ marginBottom: '10px', border: '1px solid rgba(255,255,255,0.05)', borderRadius: '4px', overflow: 'hidden' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '9px', textAlign: 'left', color: '#cbd5e1' }}>
                <thead>
                  <tr style={{ background: 'rgba(255,255,255,0.03)', borderBottom: '1px solid rgba(255,255,255,0.05)' }}>
                    <th style={{ padding: '4px' }}>目标</th>
                    <th style={{ padding: '4px' }}>IoU</th>
                    <th style={{ padding: '4px' }}>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {consensusReport.diff_matrix.map((row, i) => {
                    const statusColor = row.status === 'agreed' ? 'var(--accent-color)' : (row.status === 'conflict' ? '#ffd700' : '#ef4444');
                    const statusLabel = row.status === 'agreed' ? '一致' : (row.status === 'conflict' ? '冲突' : (row.status === 'missing_in_v2' ? 'V2缺失' : 'V1缺失'));
                    return (
                      <tr key={i} style={{ borderBottom: '1px solid rgba(255,255,255,0.03)' }}>
                        <td style={{ padding: '4px' }}>{row.v1_label || row.v2_label}</td>
                        <td style={{ padding: '4px', fontFamily: 'monospace' }}>{row.iou.toFixed(2)}</td>
                        <td style={{ padding: '4px', color: statusColor, fontWeight: 'bold' }}>{statusLabel}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* 冲突仲裁决策按钮 */}
          {!consensusReport.is_consensus && onResolveConsensus && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '5px', marginTop: '10px' }}>
              <div style={{ color: '#ffd700', fontSize: '10px', fontWeight: 'bold', marginBottom: '2px' }}>🛠️ 管理员一键仲裁决策:</div>
              <div style={{ display: 'flex', gap: '4px' }}>
                <button
                  type="button"
                  onClick={() => onResolveConsensus('use_v1')}
                  className="btn-secondary"
                  style={{ flex: 1, padding: '4px 2px', fontSize: '9px', height: '22px', border: '1px solid rgba(0, 243, 255, 0.4)', color: '#00f3ff', cursor: 'pointer' }}
                >
                  采用 V1
                </button>
                <button
                  type="button"
                  onClick={() => onResolveConsensus('use_v2')}
                  className="btn-secondary"
                  style={{ flex: 1, padding: '4px 2px', fontSize: '9px', height: '22px', border: '1px solid rgba(255, 215, 0, 0.4)', color: '#ffd700', cursor: 'pointer' }}
                >
                  采用 V2
                </button>
                <button
                  type="button"
                  onClick={() => onResolveConsensus('average')}
                  className="btn-secondary"
                  style={{ flex: 1, padding: '4px 2px', fontSize: '9px', height: '22px', border: '1px solid rgba(16, 185, 129, 0.4)', color: 'var(--accent-color)', cursor: 'pointer' }}
                >
                  融合平均
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
}
