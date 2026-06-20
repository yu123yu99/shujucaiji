import { useState, useEffect, useRef, useCallback } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import { apiFetch } from '../services/api';
import './ActiveLearningDashboard.css';

export default function ActiveLearningDashboard({ onImageSelected, showToast }) {
  const [candidates, setCandidates] = useState([]);
  const [loading, setLoading] = useState(false);
  const [driftCandidates, setDriftCandidates] = useState([]);
  const [driftLoading, setDriftLoading] = useState(false);
  const [hoveredPoint, setHoveredPoint] = useState(null);
  const [systemStatus, setSystemStatus] = useState({
    redis_connected: true,
    celery_active: true
  });

  const containerRef = useRef(null);
  const canvasRef = useRef(null);

  // 1. 从后端主动学习专属 API 动态拉取高熵未标注样本
  const fetchCandidates = useCallback(async () => {
    try {
      setLoading(true);
      const res = await apiFetch('/api/images/active-learning/candidates?limit=12');
      if (res.ok) {
        const data = await res.json();

        // 使用真实不确定度与稳定 ID 构建确定性的极坐标排名视图。
        const processed = data.map((item, idx) => {
          const rawScore = Number(item.uncertainty_score);
          const score = Number.isFinite(rawScore) ? Math.min(1, Math.max(0, rawScore)) : 0;
          const stableId = Number(item.id) || idx + 1;
          const angle = ((stableId * 137.508) % 360) * (Math.PI / 180);
          // 不确定度越高越靠近决策边界（中心点）
          const radius = (1.0 - score) * 140 + 20;
          return {
            ...item,
            x: 200 + radius * Math.cos(angle),
            y: 200 + radius * Math.sin(angle),
            radius,
            angle,
            score
          };
        });
        setCandidates(processed);
      }
    } catch (err) {
      console.error("主动学习候选集获取失败:", err);
      showToast("无法获取主动学习高熵大盘数据", "error");
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  const fetchDriftCandidates = useCallback(async () => {
    try {
      setDriftLoading(true);
      const res = await apiFetch('/api/images/active-learning/drift-candidates?limit=12');
      if (res.ok) {
        const data = await res.json();
        setDriftCandidates(data);
      }
    } catch (err) {
      console.error("加载漂移纠偏候选样本失败:", err);
    } finally {
      setDriftLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchCandidates();
    fetchDriftCandidates();
  }, [fetchCandidates, fetchDriftCandidates]);

  const loadSystemStatus = useCallback(async () => {
    try {
      const res = await apiFetch('/api/config/system-status');
      if (res.ok) {
        const data = await res.json();
        setSystemStatus(data);
      }
    } catch (err) {
      console.error("加载系统状态失败:", err);
    }
  }, []);

  useEffect(() => {
    loadSystemStatus();
    const interval = setInterval(loadSystemStatus, 5000);
    return () => clearInterval(interval);
  }, [loadSystemStatus]);

  // 2. HTML5 Canvas 二维特征空间雷域与呼吸散点动态渲染
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const W = canvas.width;
    const H = canvas.height;

    let animId = null;
    let time = 0;

    const render = () => {
      time += 0.02;
      ctx.clearRect(0, 0, W, H);

      // A. 绘制赛博雷达同心圆刻度底图
      ctx.strokeStyle = 'rgba(94, 234, 212, 0.05)';
      ctx.lineWidth = 1;
      for (let r = 40; r <= 180; r += 40) {
        ctx.beginPath();
        ctx.arc(200, 200, r, 0, Math.PI * 2);
        ctx.stroke();
      }

      // B. 绘制旋转扫过的荧光霓虹雷达扫描线
      ctx.strokeStyle = 'rgba(94, 234, 212, 0.15)';
      ctx.beginPath();
      ctx.moveTo(200, 200);
      ctx.lineTo(200 + 180 * Math.cos(time), 200 + 180 * Math.sin(time));
      ctx.stroke();

      // 绘制决策边界圈 (不确定度 = 0.5 附近)
      ctx.strokeStyle = 'rgba(217, 184, 108, 0.18)';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(200, 200, 70, 0, Math.PI * 2);
      ctx.stroke();

      // C. 绘制有极高不确定度的特征粒子
      candidates.forEach(pt => {
        const pulse = 1.0 + 0.18 * Math.sin(time * 3 + pt.id);
        const radius = (6 + pt.score * 8) * pulse;

        ctx.save();
        ctx.shadowBlur = 10 * pulse;

        // 颜色：不确定度极高时渲染玫瑰红，中等渲染荧光青
        if (pt.score > 0.75) {
          ctx.fillStyle = 'rgba(244, 63, 94, 0.85)'; // 玫瑰红
          ctx.shadowColor = '#f43f5e';
        } else {
          ctx.fillStyle = 'rgba(94, 234, 212, 0.85)'; // 霓虹青
          ctx.shadowColor = '#5eead4';
        }

        ctx.beginPath();
        ctx.arc(pt.x, pt.y, radius, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      });

      animId = requestAnimationFrame(render);
    };

    render();
    return () => cancelAnimationFrame(animId);
  }, [candidates]);

  // 3. 鼠标悬停 Canvas 检测最近特征粒子
  const handleCanvasMouseMove = (e) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;

    // 寻找在 12px 范围内的最近样本点
    let found = null;
    let minDist = 12.0;
    candidates.forEach(pt => {
      const dist = Math.hypot(pt.x - mouseX, pt.y - mouseY);
      if (dist < minDist) {
        minDist = dist;
        found = pt;
      }
    });
    setHoveredPoint(found);
  };

  const hasMeasuredUncertainty = candidates.some(item => Number(item.score) > 0);
  const candidateSubtitle = hasMeasuredUncertainty
    ? '候选集基于模型不确定度与图像哈希多样性综合排序，优先推送高价值未标注样本。'
    : '当前候选集尚未形成非零不确定度评分，系统按未标注样本与稳定 ID 进行兜底排序；重新评估后会切换为真实不确定度排序。';
  const rankingTitle = hasMeasuredUncertainty
    ? '高不确定度样本推荐'
    : '待评估样本推荐';
  const rankingMetricLabel = hasMeasuredUncertainty ? '不确定度' : '当前评分';

  // 4. 一键挖掘并推送至智能标定流水线
  const handlePushToLabel = (item) => {
    if (!item) return;
    showToast(`🛸 成功锁定${hasMeasuredUncertainty ? '高不确定度样本' : '待评估样本'}: ${item.filename}，进入智能标注！`, "success");

    // 弹性切换并唤醒上层标注卡片
    if (onImageSelected) {
      onImageSelected(item);
    }
  };

  // GSAP 精美卡片 Stagger 动效
  useGSAP(() => {
    gsap.fromTo(".active-learning-card",
      { opacity: 0, y: 25 },
      { opacity: 1, y: 0, duration: 0.55, stagger: 0.08, ease: "power2.out" }
    );
  }, { dependencies: [candidates], scope: containerRef });

  return (
    <div ref={containerRef} className="flex-column gap-20 active-learning-page" style={{ width: '100%' }}>
      {/* 头部装饰 */}
      <div className="flex-column">
        <span className="processor-canvas-title" style={{ fontSize: '18px', color: '#f3f4f6', letterSpacing: '0.5px' }}>
          🧠 主动学习与样本优先级队列
        </span>
        <span style={{ fontSize: '12px', color: 'rgba(255, 255, 255, 0.4)', marginTop: '4px' }}>
          {candidateSubtitle}
        </span>
      </div>

      {(!systemStatus.celery_active || !systemStatus.redis_connected) && (
        <div className="celery-offline-warning-banner" style={{
          padding: '10px 12px',
          background: 'rgba(234, 179, 8, 0.1)',
          border: '1px solid rgba(234, 179, 8, 0.3)',
          borderRadius: '8px',
          color: '#eab308',
          fontSize: '11px',
          lineHeight: '1.4',
          boxShadow: '0 0 12px rgba(234, 179, 8, 0.15)',
          width: '100%'
        }}>
          ⚠️ 监测到异步计算节点 (Celery Worker) 离线，相关批处理会使用本地降级通道执行；大任务建议启动 Worker 后再运行。
        </div>
      )}

      <div className="flex-row gap-20 align-start" style={{ flexWrap: 'wrap', width: '100%' }}>
        {/* 左侧：不确定度 2D 极坐标雷域大盘 */}
        <div className="glass-panel active-learning-card flex-column align-center" style={{ flex: '1 1 420px', padding: '20px', position: 'relative' }}>
          <span style={{ fontSize: '13px', fontWeight: 'bold', color: '#5eead4', borderBottom: '1px solid rgba(255,255,255,0.06)', width: '100%', paddingBottom: '10px', marginBottom: '15px' }}>
            🛰️ 不确定度排名极坐标视图
          </span>

          <div style={{ position: 'relative', width: '400px', height: '400px', backgroundColor: 'rgba(5, 8, 15, 0.45)', borderRadius: '12px', border: '1px solid rgba(255,255,255,0.05)', overflow: 'hidden' }}>
            <canvas
              ref={canvasRef}
              width={400}
              height={400}
              onMouseMove={handleCanvasMouseMove}
              style={{ display: 'block', cursor: hoveredPoint ? 'pointer' : 'default' }}
              onClick={() => hoveredPoint && handlePushToLabel(hoveredPoint)}
            />

            {/* 炫酷的悬停大图与置信度实时 HUD Preview Overlay */}
            {hoveredPoint && (
              <div className="glass-panel" style={{
                position: 'absolute',
                top: hoveredPoint.y > 200 ? '15px' : 'auto',
                bottom: hoveredPoint.y <= 200 ? '15px' : 'auto',
                left: '15px',
                right: '15px',
                backgroundColor: 'rgba(10, 15, 26, 0.85)',
                backdropFilter: 'blur(4px)',
                border: '1px solid #5eead4',
                borderRadius: '8px',
                padding: '10px',
                display: 'flex',
                gap: '10px',
                zIndex: 10,
                pointerEvents: 'none'
              }}>
                <img
                  src={`/api/images/${hoveredPoint.id}/binary`}
                  alt=""
                  style={{ width: '80px', height: '60px', objectFit: 'cover', borderRadius: '4px', border: '1px solid rgba(255,255,255,0.1)' }}
                />
                <div className="flex-column justify-center" style={{ flex: 1 }}>
                  <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#f3f4f6' }}>{hoveredPoint.filename}</span>
                  <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.5)', marginTop: '3px' }}>
                    {rankingMetricLabel}: <b style={{ color: hoveredPoint.score > 0.75 ? '#f43f5e' : '#5eead4' }}>{hoveredPoint.score.toFixed(3)}</b>
                  </span>
                  <span style={{ fontSize: '9px', color: '#d9b86c', marginTop: '2px', fontWeight: 'bold' }}>
                    🚨 点击此点立刻一键派发标注
                  </span>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* 右侧：双通道样本智能排队表 */}
        <div className="flex-row gap-20" style={{ flex: '2 1 600px', flexWrap: 'wrap', minHeight: '442px' }}>

          {/* 通道 1：高不确定度未标注样本推送 */}
          <div className="glass-panel active-learning-card flex-column" style={{ flex: '1 1 280px', padding: '20px' }}>
            <span style={{ fontSize: '13px', fontWeight: 'bold', color: '#d9b86c', borderBottom: '1px solid rgba(255,255,255,0.06)', paddingBottom: '10px', marginBottom: '15px' }}>
              {rankingTitle}
            </span>

            {loading ? (
              <div className="flex-column align-center justify-center" style={{ flex: 1, gap: '10px' }}>
                <div style={{ width: '20px', height: '20px', border: '2px solid rgba(56, 189, 248, 0.2)', borderTopColor: '#8db7e8', borderRadius: '50%', animation: 'spin 0.8s linear infinite' }} />
                <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.4)', fontFamily: 'monospace' }}>正在扫描...</span>
              </div>
            ) : candidates.length === 0 ? (
              <div className="flex-column align-center justify-center" style={{ flex: 1, color: 'rgba(255,255,255,0.3)', fontSize: '11px' }}>
                🟢 大盘已标注完毕，飞轮运转完美！
              </div>
            ) : (
              <div className="flex-column gap-8" style={{ width: '100%' }}>
                {candidates.map((item, idx) => (
                  <div
                    key={item.id}
                    className="flex-row align-center justify-between"
                    style={{
                      backgroundColor: 'rgba(255,255,255,0.02)',
                      border: '1px solid rgba(255,255,255,0.04)',
                      borderRadius: '8px',
                      padding: '8px 12px',
                      transition: 'all 0.25s ease'
                    }}
                  >
                    <div className="flex-row align-center gap-10">
                      <span style={{ fontSize: '11px', fontWeight: 'bold', color: 'rgba(255,255,255,0.3)', width: '15px' }}>
                        {String(idx + 1).padStart(2, '0')}
                      </span>
                      <img
                        src={`/api/images/${item.id}/binary`}
                        alt=""
                        style={{ width: '45px', height: '35px', objectFit: 'cover', borderRadius: '4px', border: '1px solid rgba(255,255,255,0.05)' }}
                      />
                      <div className="flex-column">
                        <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#f3f4f6' }}>{item.filename.substring(0, 15)}...</span>
                        <span style={{ fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginTop: '2px' }}>
                          {rankingMetricLabel}: <b style={{ color: item.score > 0.75 ? '#f43f5e' : '#d9b86c' }}>{item.score.toFixed(3)}</b>
                        </span>
                      </div>
                    </div>

                    <button
                      onClick={() => handlePushToLabel(item)}
                      className="btn-primary"
                      style={{
                        padding: '4px 10px',
                        fontSize: '10px',
                        height: '24px',
                        backgroundColor: item.score > 0.75 ? 'rgba(244, 63, 94, 0.25)' : 'rgba(94, 234, 212, 0.25)',
                        borderColor: item.score > 0.75 ? '#f43f5e' : '#5eead4',
                        color: item.score > 0.75 ? '#ef8f8f' : '#5eead4'
                      }}
                    >
                      🛸 挖掘
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 通道 2：跨帧追踪漂移预警纠偏通道 */}
          <div className="glass-panel active-learning-card flex-column" style={{ flex: '1 1 280px', padding: '20px' }}>
            <span style={{ fontSize: '13px', fontWeight: 'bold', color: '#f43f5e', borderBottom: '1px solid rgba(255,255,255,0.06)', paddingBottom: '10px', marginBottom: '15px' }}>
              ⚠️ 跨帧跟踪漂移预警纠偏通道
            </span>

            {driftLoading ? (
              <div className="flex-column align-center justify-center" style={{ flex: 1, gap: '10px' }}>
                <div style={{ width: '20px', height: '20px', border: '2px solid rgba(244, 63, 94, 0.2)', borderTopColor: '#f43f5e', borderRadius: '50%', animation: 'spin 0.8s linear infinite' }} />
                <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.4)', fontFamily: 'monospace' }}>正在诊断...</span>
              </div>
            ) : driftCandidates.length === 0 ? (
              <div className="flex-column align-center justify-center" style={{ flex: 1, color: 'rgba(255,255,255,0.3)', fontSize: '11px' }}>
                🟢 跟踪完美：当前无漂移预警，时序稳定性极佳！
              </div>
            ) : (
              <div className="flex-column gap-8" style={{ width: '100%' }}>
                {driftCandidates.map((item, idx) => (
                  <div
                    key={item.id}
                    className="flex-row align-center justify-between"
                    style={{
                      backgroundColor: 'rgba(255,255,255,0.02)',
                      border: '1px solid rgba(244, 63, 94, 0.15)',
                      borderRadius: '8px',
                      padding: '8px 12px',
                      transition: 'all 0.25s ease',
                      boxShadow: 'inset 0 0 10px rgba(244, 63, 94, 0.03)'
                    }}
                  >
                    <div className="flex-row align-center gap-10">
                      <span style={{ fontSize: '11px', fontWeight: 'bold', color: 'rgba(244, 63, 94, 0.4)', width: '15px' }}>
                        {String(idx + 1).padStart(2, '0')}
                      </span>
                      <img
                        src={`/api/images/${item.id}/binary`}
                        alt=""
                        style={{ width: '45px', height: '35px', objectFit: 'cover', borderRadius: '4px', border: '1px solid rgba(244, 63, 94, 0.2)' }}
                      />
                      <div className="flex-column">
                        <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#f3f4f6' }}>{item.filename.substring(0, 15)}...</span>
                        <span style={{ fontSize: '9px', color: 'rgba(244, 63, 94, 0.8)', marginTop: '2px', fontWeight: 'bold' }}>
                          ⚠️ 检测到目标漂移
                        </span>
                      </div>
                    </div>

                    <button
                      onClick={() => handlePushToLabel(item)}
                      className="btn-primary"
                      style={{
                        padding: '4px 10px',
                        fontSize: '10px',
                        height: '24px',
                        backgroundColor: 'rgba(244, 63, 94, 0.25)',
                        borderColor: '#f43f5e',
                        color: '#ef8f8f'
                      }}
                    >
                      🛠️ 纠偏
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

        </div>
      </div>

      <style>{`
        @keyframes spin {
          to { transform: rotate(360deg); }
        }
      `}</style>
    </div>
  );
}
