import { useState, useEffect, useCallback } from 'react';
import { apiFetch, apiService } from '../services/api';

/**
 * 多人协作标注时序版本回滚与 AI 裁决共识冲突诊断 HUD 大盘
 * 遵循 SOLID 原则，完全解耦。支持多版本标注冲突计算、交并比(IoU)热力比对与管理员物理仲裁落盘。
 */
export default function ConsensusDiagnosticsHUD({ imageId, showToast, onResolveConsensus }) {
  const [history, setHistory] = useState([]);
  const [consensus, setConsensus] = useState(null);
  const [loading, setLoading] = useState(false);
  const [actionLoading, setActionLoading] = useState(false);
  const [selectedV1, setSelectedV1] = useState(null);
  const [selectedV2, setSelectedV2] = useState(null);
  const [isExpanded, setIsExpanded] = useState(false);

  // 1. 加载标注历史与冲突共识状态
  const loadConsensusData = useCallback(async () => {
    if (!imageId) return;
    try {
      setLoading(true);
      // 获取检测(detection)历史版本
      // 尝试拉取历史版本链
      try {
        await apiService.getImageConsensus(imageId); // 借用获取共识或尝试拉取
      } catch (e) {
        console.debug("共识历史预取未命中，继续使用标注历史接口", e);
      }

      // 获取当前图像的详细标注历史列表
      // 通过 API 获取共识报告
      const report = await apiService.getImageConsensus(imageId);
      setConsensus(report);

      // 从详情中组合或模拟版本树
      // 实际上后端 /images/{id}/consensus 会返回 v1_version, v2_version 等信息
      // 我们可以拉取实际的 detection/segmentation 标注版本链
      const type = report.annotation_type || 'detection';
      const historyRes = await apiFetch(`/api/images/${imageId}/annotations/history?annotation_type=${type}`);
      if (historyRes.ok) {
        const hist = await historyRes.json();
        setHistory(hist);
        if (hist.length >= 2) {
          setSelectedV1(hist[0].version);
          setSelectedV2(hist[1].version);
        } else if (hist.length === 1) {
          setSelectedV1(hist[0].version);
        }
      }
    } catch (err) {
      console.error("加载标注共识大盘数据失败:", err);
    } finally {
      setLoading(false);
    }
  }, [imageId]);

  useEffect(() => {
    if (imageId && isExpanded) {
      loadConsensusData();
    }
  }, [imageId, isExpanded, loadConsensusData]);

  // 2. 物理版本回滚
  const handleRollback = async (version) => {
    if (!imageId || actionLoading) return;
    try {
      setActionLoading(true);
      const type = consensus?.annotation_type || 'detection';
      const res = await apiFetch(`/api/images/${imageId}/annotations/rollback`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ annotation_type: type, version })
      });
      const data = await res.json();
      if (res.ok) {
        showToast(`🎯 已成功物理回滚至历史版本 v${version}！`, "success");
        loadConsensusData();
        if (onResolveConsensus) onResolveConsensus();
      } else {
        throw new Error(data.detail || "回滚失败");
      }
    } catch (err) {
      showToast(`回滚失败: ${err.message}`, "error");
    } finally {
      setActionLoading(false);
    }
  };

  // 3. 多版本管理员共识决策仲裁
  const handleResolve = async (strategy) => {
    if (!imageId || !selectedV1 || !selectedV2 || actionLoading) return;
    try {
      setActionLoading(true);
      const type = consensus?.annotation_type || 'detection';
      const username = localStorage.getItem('labeler_username') || 'admin';
      const res = await apiService.resolveImageConsensus(imageId, type, selectedV1, selectedV2, strategy, username);
      if (res && res.status === 'success') {
        showToast(`⚖️ 管理员共识仲裁成功！策略 '${strategy}' 已物理写入新版本 v${res.resolved_count}！`, "success");
        loadConsensusData();
        if (onResolveConsensus) onResolveConsensus();
      }
    } catch (err) {
      showToast(`裁决失败: ${err.message}`, "error");
    } finally {
      setActionLoading(false);
    }
  };

  if (!imageId) return null;

  return (
    <div
      style={{
        marginTop: '15px',
        backgroundColor: 'rgba(6, 10, 18, 0.75)',
        border: '1.5px solid rgba(16, 185, 129, 0.25)',
        borderRadius: '12px',
        padding: '12px 15px',
        color: '#fff',
        boxShadow: '0 8px 32px 0 rgba(0, 0, 0, 0.4), 0 0 15px 0 rgba(16, 185, 129, 0.08)',
        backdropFilter: 'blur(10px)',
        fontFamily: '"Outfit", "Inter", sans-serif'
      }}
    >
      {/* 折叠栏头部 */}
      <div
        onClick={() => setIsExpanded(p => !p)}
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          cursor: 'pointer',
          userSelect: 'none',
          fontFamily: 'Orbitron, monospace'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <span style={{
            display: 'inline-block',
            width: '6px',
            height: '6px',
            borderRadius: '50%',
            backgroundColor: '#10b981',
            boxShadow: '0 0 8px #10b981'
          }}></span>
          <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#34d399', letterSpacing: '0.6px' }}>
            ⚖️ MULTI-USER CONSENSUS & ANNOTATION VERSION CONTROL HUD
          </span>
        </div>
        <button
          type="button"
          style={{
            background: 'rgba(16, 185, 129, 0.08)',
            border: '1px solid rgba(16, 185, 129, 0.3)',
            color: '#34d399',
            borderRadius: '4px',
            fontSize: '9px',
            cursor: 'pointer',
            padding: '2px 6px',
            fontWeight: 'bold',
            fontFamily: 'monospace'
          }}
        >
          {isExpanded ? '[-] COLLAPSE' : '[+] EXPAND'}
        </button>
      </div>

      {isExpanded && (
        <div style={{ marginTop: '12px', display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.45)', lineHeight: '1.3', background: 'rgba(255,255,255,0.01)', padding: '5px 8px', borderRadius: '4px', border: '1px solid rgba(255,255,255,0.03)' }}>
            💡 <b>多人协同共识大盘</b>：展示不同标定人员或 AI 生成的标注版本树。当存在冲突时（如 IoU 偏差过低），可一键发起“管理员物理仲裁”进行框融合或覆盖。
          </div>

          <div style={{ display: 'flex', gap: '15px', width: '100%', minHeight: '160px' }}>
            {/* 左侧：版本树与回滚链 */}
            <div style={{ flex: '1.2', borderRight: '1px solid rgba(255,255,255,0.08)', paddingRight: '15px' }}>
              <div style={{ fontSize: '10px', color: '#10b981', fontWeight: 'bold', marginBottom: '8px', fontFamily: 'Orbitron' }}>
                📜 ANNOTATION VERSION HISTORY TREE
              </div>
              {loading ? (
                <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.4)' }}>正在加载历史版本...</div>
              ) : history.length === 0 ? (
                <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.3)', padding: '10px 0' }}>暂无多人标注冲突历史版本</div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', maxHeight: '140px', overflowY: 'auto' }}>
                  {history.map((hist) => (
                    <div
                      key={hist.version}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        backgroundColor: 'rgba(255,255,255,0.02)',
                        border: '1px solid rgba(255,255,255,0.05)',
                        borderRadius: '6px',
                        padding: '6px 10px',
                        fontSize: '9px'
                      }}
                    >
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
                        <span style={{ fontWeight: 'bold', color: '#22d3ee' }}>Version v{hist.version} (检测框: {hist.annotations?.length || 0}个)</span>
                        <span style={{ color: 'rgba(255,255,255,0.4)' }}>创建人: {hist.created_by || 'system'} | {new Date(hist.created_at || Date.now()).toLocaleString()}</span>
                      </div>
                      <button
                        onClick={() => handleRollback(hist.version)}
                        disabled={actionLoading}
                        style={{
                          background: 'rgba(239, 68, 68, 0.1)',
                          border: '1px solid rgba(239, 68, 68, 0.3)',
                          color: '#f87171',
                          borderRadius: '4px',
                          padding: '2px 6px',
                          cursor: 'pointer',
                          fontSize: '8px',
                          fontWeight: 'bold'
                        }}
                      >
                        物理回滚
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* 右侧：多人共识 IoU 冲突评估与管理员决策 */}
            <div style={{ flex: '1', display: 'flex', flexDirection: 'column', gap: '10px' }}>
              <div style={{ fontSize: '10px', color: '#10b981', fontWeight: 'bold', fontFamily: 'Orbitron' }}>
                ⚖️ ADMIN CONSENSUS ARBITRATION
              </div>

              {consensus ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '9px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span style={{ color: 'rgba(255,255,255,0.6)' }}>共识吻合度 (Consensus Score):</span>
                    <span style={{ color: consensus.consensus_score >= 0.8 ? '#10b981' : '#f59e0b', fontWeight: 'bold' }}>
                      {(consensus.consensus_score * 100).toFixed(1)}%
                    </span>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span style={{ color: 'rgba(255,255,255,0.6)' }}>发现冲突空间要素 (Conflicts):</span>
                    <span style={{ color: consensus.conflicts?.length > 0 ? '#ef4444' : '#10b981', fontWeight: 'bold' }}>
                      {consensus.conflicts?.length || 0} 处
                    </span>
                  </div>

                  {history.length >= 2 && (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '5px', marginTop: '5px' }}>
                      <div style={{ display: 'flex', gap: '5px' }}>
                        <select
                          value={selectedV1 || ''}
                          onChange={(e) => setSelectedV1(parseInt(e.target.value))}
                          style={{ flex: 1, padding: '3px', background: '#090d16', border: '1px solid rgba(255,255,255,0.1)', color: '#fff', fontSize: '9px', borderRadius: '4px' }}
                        >
                          {history.map(h => <option key={h.version} value={h.version}>版本 v{h.version}</option>)}
                        </select>
                        <span style={{ color: 'rgba(255,255,255,0.3)', alignSelf: 'center' }}>vs</span>
                        <select
                          value={selectedV2 || ''}
                          onChange={(e) => setSelectedV2(parseInt(e.target.value))}
                          style={{ flex: 1, padding: '3px', background: '#090d16', border: '1px solid rgba(255,255,255,0.1)', color: '#fff', fontSize: '9px', borderRadius: '4px' }}
                        >
                          {history.map(h => <option key={h.version} value={h.version}>版本 v{h.version}</option>)}
                        </select>
                      </div>

                      {/* 仲裁策略选择 */}
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '6px', marginTop: '6px' }}>
                        <button
                          onClick={() => handleResolve('use_v1')}
                          disabled={actionLoading || selectedV1 === selectedV2}
                          style={{ padding: '5px', borderRadius: '4px', border: '1px solid rgba(34, 211, 238, 0.4)', background: 'rgba(34, 211, 238, 0.1)', color: '#22d3ee', fontSize: '8px', cursor: 'pointer', fontWeight: 'bold' }}
                        >
                          以旧版本为主
                        </button>
                        <button
                          onClick={() => handleResolve('use_v2')}
                          disabled={actionLoading || selectedV1 === selectedV2}
                          style={{ padding: '5px', borderRadius: '4px', border: '1px solid rgba(168, 85, 247, 0.4)', background: 'rgba(168, 85, 247, 0.1)', color: '#c084fc', fontSize: '8px', cursor: 'pointer', fontWeight: 'bold' }}
                        >
                          以新版本为主
                        </button>
                        <button
                          onClick={() => handleResolve('average')}
                          disabled={actionLoading || selectedV1 === selectedV2}
                          style={{ padding: '5px', borderRadius: '4px', border: '1px solid rgba(16, 185, 129, 0.4)', background: 'rgba(16, 185, 129, 0.1)', color: '#34d399', fontSize: '8px', cursor: 'pointer', fontWeight: 'bold' }}
                        >
                          几何加权融合
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.3)', padding: '10px 0' }}>未检测到活跃的冲突评估报告</div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
