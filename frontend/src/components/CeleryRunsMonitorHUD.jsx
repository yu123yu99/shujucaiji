import { useState, useEffect, useRef, useCallback } from 'react';
import { apiService } from '../services/api';

/**
 * 分布式 Celery Worker 算力监控与全局微调 Runs 训练曲线高清动态大盘
 * 遵循 SOLID 原则，完全解耦。使用 Canvas 绘制高保真 HSL calibrated 渐变折线曲线图。
 */
export default function CeleryRunsMonitorHUD({ showToast }) {
  const [isExpanded, setIsExpanded] = useState(false);
  const [workers, setWorkers] = useState([]);
  const [runs, setRuns] = useState([]);
  const [selectedRunId, setSelectedRunId] = useState(null);
  const [runMetrics, setRunMetrics] = useState([]);
  const [runMetricsError, setRunMetricsError] = useState('');
  const canvasRef = useRef(null);

  // 1. 获取 Workers 与 Runs 列表
  const loadSystemInfo = useCallback(async () => {
    try {
      const workerRes = await apiService.getCeleryWorkers();
      setWorkers(workerRes || []);

      const runsRes = await apiService.getFineTuneRuns();
      setRuns(runsRes || []);
      if (runsRes && runsRes.length > 0) {
        setSelectedRunId(prev => prev || runsRes[0].task_id);
      }
    } catch (err) {
      console.error("加载 Celery/Runs 信息失败:", err);
    }
  }, []);

  // 2. 清理离线不活跃 Workers
  const handleCleanupWorkers = async () => {
    try {
      await apiService.cleanupOfflineWorkers();
      showToast("🧹 不活跃的离线 Worker 已全部物理清除成功！", "success");
      loadSystemInfo();
    } catch (err) {
      showToast(`清除失败: ${err.message}`, "error");
    }
  };

  // 3. 获取特定 Run 的训练曲线指标
  const loadRunDetail = useCallback(async (runId) => {
    if (!runId) return;
    setRunMetrics([]);
    setRunMetricsError('');
    try {
      const detail = await apiService.getFineTuneRunDetail(runId);
      if (detail && Array.isArray(detail.metrics) && detail.metrics.length > 0) {
        setRunMetrics(detail.metrics);
      } else {
        setRunMetricsError('该训练任务尚无可用指标。');
      }
    } catch (error) {
      console.error("加载训练指标失败:", error);
      setRunMetricsError('训练指标读取失败，请检查任务日志。');
    }
  }, []);

  useEffect(() => {
    if (isExpanded) {
      loadSystemInfo();
    }
  }, [isExpanded, loadSystemInfo]);

  useEffect(() => {
    if (selectedRunId && isExpanded) {
      loadRunDetail(selectedRunId);
    }
  }, [selectedRunId, isExpanded, loadRunDetail]);

  // 4. 使用 Canvas 高性能自研渲染器绘制训练指标双轴发光折线图
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const W = canvas.width;
    const H = canvas.height;
    if (runMetrics.length === 0) {
      ctx.clearRect(0, 0, W, H);
      return;
    }
    const padding = 30;
    const graphW = W - padding * 2;
    const graphH = H - padding * 2;

    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = '#06080d';
    ctx.fillRect(0, 0, W, H);

    // 网格线
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.03)';
    ctx.lineWidth = 1;
    for (let i = 1; i <= 4; i++) {
      const gy = padding + (graphH / 5) * i;
      ctx.beginPath(); ctx.moveTo(padding, gy); ctx.lineTo(W - padding, gy); ctx.stroke();
      const gx = padding + (graphW / 5) * i;
      ctx.beginPath(); ctx.moveTo(gx, padding); ctx.lineTo(gx, H - padding); ctx.stroke();
    }

    // 坐标轴
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.15)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padding, padding);
    ctx.lineTo(padding, H - padding);
    ctx.lineTo(W - padding, H - padding);
    ctx.stroke();

    const maxEpoch = runMetrics.length;
    const maxLoss = Math.max(...runMetrics.map(m => m.loss)) || 1.0;

    // 绘制 Loss 折线 (发光粉红) 与面积填充
    ctx.beginPath();
    runMetrics.forEach((m, idx) => {
      const cx = padding + (idx / (maxEpoch - 1)) * graphW;
      const cy = H - padding - (m.loss / maxLoss) * graphH;
      if (idx === 0) ctx.moveTo(cx, cy);
      else ctx.lineTo(cx, cy);
    });
    ctx.strokeStyle = '#ff0055';
    ctx.lineWidth = 2;
    ctx.shadowBlur = 8;
    ctx.shadowColor = '#ff0055';
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Loss 渐变填充
    const lossGrad = ctx.createLinearGradient(0, padding, 0, H - padding);
    lossGrad.addColorStop(0, 'rgba(255, 0, 85, 0.15)');
    lossGrad.addColorStop(1, 'rgba(255, 0, 85, 0.0)');
    ctx.lineTo(padding + graphW, H - padding);
    ctx.lineTo(padding, H - padding);
    ctx.fillStyle = lossGrad;
    ctx.fill();

    // 绘制 Accuracy 折线 (极客青) 与面积填充
    ctx.beginPath();
    runMetrics.forEach((m, idx) => {
      const cx = padding + (idx / (maxEpoch - 1)) * graphW;
      const cy = H - padding - m.accuracy * graphH; // accuracy 范围 [0, 1]
      if (idx === 0) ctx.moveTo(cx, cy);
      else ctx.lineTo(cx, cy);
    });
    ctx.strokeStyle = '#00f6ff';
    ctx.lineWidth = 2;
    ctx.shadowBlur = 8;
    ctx.shadowColor = '#00f6ff';
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Accuracy 渐变填充
    const accGrad = ctx.createLinearGradient(0, padding, 0, H - padding);
    accGrad.addColorStop(0, 'rgba(0, 246, 255, 0.15)');
    accGrad.addColorStop(1, 'rgba(0, 246, 255, 0.0)');
    ctx.lineTo(padding + graphW, H - padding);
    ctx.lineTo(padding, H - padding);
    ctx.fillStyle = accGrad;
    ctx.fill();

    // 绘制端点圆圈
    runMetrics.forEach((m, idx) => {
      const cx = padding + (idx / (maxEpoch - 1)) * graphW;
      const cyLoss = H - padding - (m.loss / maxLoss) * graphH;
      const cyAcc = H - padding - m.accuracy * graphH;

      ctx.beginPath(); ctx.arc(cx, cyLoss, 3, 0, 2 * Math.PI); ctx.fillStyle = '#ff0055'; ctx.fill();
      ctx.beginPath(); ctx.arc(cx, cyAcc, 3, 0, 2 * Math.PI); ctx.fillStyle = '#00f6ff'; ctx.fill();
    });

  }, [runMetrics]);

  return (
    <div
      style={{
        marginTop: '15px',
        backgroundColor: 'rgba(6, 10, 18, 0.75)',
        border: '1.5px solid rgba(234, 179, 8, 0.25)',
        borderRadius: '12px',
        padding: '12px 15px',
        color: '#fff',
        boxShadow: '0 8px 32px 0 rgba(0, 0, 0, 0.4), 0 0 15px 0 rgba(234, 179, 8, 0.08)',
        backdropFilter: 'blur(10px)',
        fontFamily: '"Outfit", "Inter", sans-serif'
      }}
    >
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
            backgroundColor: '#eab308',
            boxShadow: '0 0 8px #eab308'
          }}></span>
          <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#fde047', letterSpacing: '0.6px' }}>
            🛰️ CELERY worker CLUSTER & FINETUNE RUNS METRICS HUD
          </span>
        </div>
        <button
          type="button"
          style={{
            background: 'rgba(234, 179, 8, 0.08)',
            border: '1px solid rgba(234, 179, 8, 0.3)',
            color: '#fde047',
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
            💡 <b>异构算力与微调诊断大屏</b>：展示集群中各异构 Celery 计算节点生存负载与 Runs 全生命周期训练精度折线图。粉色曲线为 <b>训练 Loss</b>，青色曲线为 <b>准确率 Accuracy</b>。
          </div>

          <div style={{ display: 'flex', gap: '15px', width: '100%', minHeight: '180px' }}>

            {/* 左侧：Worker 算力底座监控 */}
            <div style={{ flex: '1.1', borderRight: '1px solid rgba(255,255,255,0.08)', paddingRight: '15px', display: 'flex', flexDirection: 'column' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
                <span style={{ fontSize: '10px', color: '#eab308', fontWeight: 'bold', fontFamily: 'Orbitron' }}>📡 worker NODES ({workers.length})</span>
                <button
                  onClick={handleCleanupWorkers}
                  style={{
                    background: 'rgba(255,255,255,0.05)',
                    border: '1px solid rgba(255,255,255,0.1)',
                    color: 'rgba(255,255,255,0.7)',
                    borderRadius: '4px',
                    fontSize: '8px',
                    padding: '2px 6px',
                    cursor: 'pointer'
                  }}
                >
                  清除离线
                </button>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', maxHeight: '130px', overflowY: 'auto' }}>
                {workers.length === 0 ? (
                  <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.3)', padding: '10px 0' }}>暂未发现活跃 Worker 节点，系统处于单机兜底模式</div>
                ) : (
                  workers.map((w, idx) => (
                    <div
                      key={idx}
                      style={{
                        backgroundColor: 'rgba(255,255,255,0.02)',
                        border: '1px solid rgba(255,255,255,0.04)',
                        borderRadius: '6px',
                        padding: '6px 8px',
                        fontSize: '8px',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '2px'
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontWeight: 'bold' }}>
                        <span style={{ color: '#00f6ff' }}>{w.name?.substring(0, 18)}...</span>
                        <span style={{ color: w.status === 'active' ? '#10b981' : '#f59e0b' }}>
                          ● {w.status?.toUpperCase()}
                        </span>
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', color: 'rgba(255,255,255,0.45)' }}>
                        <span>Device: {w.device || 'CPU'} | VRAM: {w.free_vram_gb || 0}GB</span>
                        <span>Concurrency: {w.concurrency || 1}</span>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* 右侧：Runs 折线发光大图 */}
            <div style={{ flex: '1.4', display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '10px', color: '#eab308', fontWeight: 'bold', fontFamily: 'Orbitron' }}>📈 TRAINING CURVE ANALYSIS</span>
                <select
                  value={selectedRunId || ''}
                  onChange={(e) => setSelectedRunId(e.target.value)}
                  style={{ padding: '2px 4px', background: '#090d16', border: '1px solid rgba(255,255,255,0.1)', color: '#fff', fontSize: '9px', borderRadius: '4px', maxWidth: '140px' }}
                >
                  {runs.length === 0 ? (
                    <option value="">暂无训练 Runs</option>
                  ) : (
                    runs.map(r => <option key={r.task_id} value={r.task_id}>{r.backbone || 'Run'} ({r.task_id.substring(0, 6)})</option>)
                  )}
                </select>
              </div>

              <div style={{ position: 'relative', flex: 1 }}>
                <canvas
                  ref={canvasRef}
                  width={340}
                  height={130}
                  style={{
                    border: '1px solid rgba(255,255,255,0.06)',
                    borderRadius: '6px',
                    backgroundColor: '#06080d',
                    display: 'block',
                    width: '100%',
                    height: '100%'
                  }}
                />
                {runMetrics.length === 0 && (
                  <div style={{
                    position: 'absolute',
                    inset: 0,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    color: 'rgba(255,255,255,0.42)',
                    fontSize: '10px',
                    textAlign: 'center',
                    padding: '12px'
                  }}>
                    {runMetricsError || '请选择包含真实训练指标的 Run。'}
                  </div>
                )}
              </div>
            </div>

          </div>

        </div>
      )}
    </div>
  );
}
