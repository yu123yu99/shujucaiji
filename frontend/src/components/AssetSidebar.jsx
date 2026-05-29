import React, { useState } from 'react';
import { apiService } from '../services/api';

/**
 * 标注资产侧边栏组件
 * 符合 SOLID 单一职责原则，将已标注资产展现与数据集一键打包导出逻辑合并封装
 */
export default function AssetSidebar({
  selectedImage,
  taskType,
  classLabel,
  bboxes,
  setBboxes,
  showToast,
  handleExport,
  minConfidence = 0.0,
  setMinConfidence,
  onClearLowConfAI,
  onAcceptAllAI
}) {
  const [consensusReport, setConsensusReport] = useState(null);
  const [consensusLoading, setConsensusLoading] = useState(false);
  const [showConsensusPanel, setShowConsensusPanel] = useState(false);

  const runConsensusCheck = async () => {
    if (!selectedImage) return;
    setConsensusLoading(true);
    try {
      const res = await apiService.getImageConsensus(selectedImage.id);
      setConsensusReport(res);
      setShowConsensusPanel(true);
      if (res.is_consensus) {
        showToast("✓ 多版本共识检测通过！无空间几何冲突。", "success");
      } else {
        showToast(`⚠️ 检测到 ${res.conflicts.length} 处标注版本冲突！`, "warning");
      }
    } catch (err) {
      showToast(`共识比对计算失败: ${err.message}`, "error");
    } finally {
      setConsensusLoading(false);
    }
  };

  return (
    <div className="double-bezel-outer">
      <div className="double-bezel-inner sidebar-panel">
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
                      <button 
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
          <>
            <hr className="labeler-assets-hr" />
            <h3 className="labeler-export-title" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span>👥 多人共识审查</span>
              <button
                onClick={runConsensusCheck}
                disabled={consensusLoading}
                className="btn-secondary"
                style={{ padding: '2px 8px', fontSize: '10px', height: '20px', border: '1px solid rgba(16, 185, 129, 0.4)', color: 'var(--accent-color)' }}
              >
                {consensusLoading ? '计算中...' : '⚡ 运行比对'}
              </button>
            </h3>
            
            {showConsensusPanel && consensusReport && (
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
                
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '10px' }}>
                  <span>对比版本:</span>
                  <span style={{ color: '#94a3b8' }}>V{consensusReport.v1_version} vs V{consensusReport.v2_version}</span>
                </div>
                
                {consensusReport.is_consensus ? (
                  <div style={{ color: 'var(--accent-color)', display: 'flex', gap: '4px', alignItems: 'center' }}>
                    <span>✓ 所有空间标注均达成一致共识。</span>
                  </div>
                ) : (
                  <div style={{ maxHeight: '120px', overflowY: 'auto' }} className="consensus-conflicts-list">
                    <div style={{ color: '#ef4444', fontWeight: 'bold', marginBottom: '6px' }}>
                      ⚠️ 冲突点列表 ({consensusReport.conflicts.length}):
                    </div>
                    {consensusReport.conflicts.map((c, i) => (
                      <div key={i} style={{ 
                        padding: '4px 6px', 
                        background: 'rgba(239, 68, 68, 0.08)', 
                        borderLeft: '2px solid #ef4444', 
                        marginBottom: '4px',
                        fontSize: '10px',
                        lineHeight: '1.3'
                      }}>
                        {c.message}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </>
        )}

        <hr className="labeler-assets-hr" />

        {/* 平台数据集导出大盘 */}
        <h3 className="labeler-export-title">一键打包导出</h3>
        <p className="labeler-export-desc">
          将图库中全部“已标注”样本自动切分为训练集/验证集，并生成标准化标签文件导出。
        </p>

        <div className="flex-column gap-10">
          <button 
            onClick={() => handleExport('coco')} 
            className="btn-premium-action labeler-export-btn" 
          >
            <span>📦 导出 COCO 实例分割</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
          <button 
            onClick={() => handleExport('yolo')} 
            className="btn-premium-action labeler-export-btn" 
          >
            <span>🔥 导出 YOLO 目标检测</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
          <button 
            onClick={() => handleExport('imagenet')} 
            className="btn-premium-action labeler-export-btn" 
          >
            <span>📚 导出 ImageNet 分类集</span>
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
