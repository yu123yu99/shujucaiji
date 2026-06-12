import { useState, useEffect, useRef, useCallback } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import { apiService } from '../services/api';

export default function RunsCompareDashboard({ showToast }) {
  const containerRef = useRef(null);
  const tooltipRef = useRef(null);

  // 状态：历史 runs 列表
  const [runsList, setRunsList] = useState([]);
  const [selectedRunIdA, setSelectedRunIdA] = useState('');
  const [selectedRunIdB, setSelectedRunIdB] = useState('');

  // 状态：选中的 run 详情
  const [runDetailA, setRunDetailA] = useState(null);
  const [runDetailB, setRunDetailB] = useState(null);

  // 状态：当前对比的指标类型 ('loss' | 'accuracy' | 'val_accuracy')
  const [metricType, setMetricType] = useState('loss');
  const [theme, setTheme] = useState('dark');
  const [hoveredPoint, setHoveredPoint] = useState(null);

  // 主题属性观察者，亮暗主题完美动态自适应
  useEffect(() => {
    const checkTheme = () => {
      const currentTheme = document.body.getAttribute('data-theme') || 'dark';
      setTheme(currentTheme);
    };

    checkTheme();

    const observer = new MutationObserver((mutations) => {
      mutations.forEach((mutation) => {
        if (mutation.type === 'attributes' && mutation.attributeName === 'data-theme') {
          checkTheme();
        }
      });
    });

    observer.observe(document.body, { attributes: true });
    return () => observer.disconnect();
  }, []);

  // 首次载入或刷新时获取 runs 列表
  const fetchRunsList = useCallback(async () => {
    try {
      const data = await apiService.getFineTuneRuns();
      setRunsList(data || []);

      // 如果列表不为空，且未选择 Run A，则默认选择最近的一个
      if (data && data.length > 0) {
        setSelectedRunIdA(prev => prev || data[0].task_id);
      }
    } catch (err) {
      console.error('获取历史Runs列表失败:', err);
      showToast('拉取历史微调Runs失败: ' + err.message, 'error');
    }
  }, [showToast]);

  useEffect(() => {
    fetchRunsList();
  }, [fetchRunsList]);

  // 轮询刷新 Runs 列表（如果有正在训练的任务，或者为了保持实时）
  useEffect(() => {
    const interval = setInterval(() => {
      fetchRunsList();
    }, 10000);
    return () => clearInterval(interval);
  }, [fetchRunsList]);

  // 加载 Run A 的详细指标
  useEffect(() => {
    if (!selectedRunIdA) {
      setRunDetailA(null);
      return;
    }
    const loadDetail = async () => {
      try {
        const detail = await apiService.getFineTuneRunDetail(selectedRunIdA);
        setRunDetailA(detail);
      } catch (err) {
        console.error(`加载Run A (${selectedRunIdA}) 详情失败:`, err);
      }
    };
    loadDetail();
  }, [selectedRunIdA]);

  // 加载 Run B 的详细指标
  useEffect(() => {
    if (!selectedRunIdB) {
      setRunDetailB(null);
      return;
    }
    const loadDetail = async () => {
      try {
        const detail = await apiService.getFineTuneRunDetail(selectedRunIdB);
        setRunDetailB(detail);
      } catch (err) {
        console.error(`加载Run B (${selectedRunIdB}) 详情失败:`, err);
      }
    };
    loadDetail();
  }, [selectedRunIdB]);

  // 动画入场效果
  useGSAP(() => {
    gsap.fromTo('.runs-dashboard-card',
      { opacity: 0, y: 30, scale: 0.98 },
      { opacity: 1, y: 0, scale: 1, duration: 0.6, ease: 'power2.out' }
    );
  }, { scope: containerRef });

  useEffect(() => {
    if (hoveredPoint && tooltipRef.current) {
      gsap.fromTo(tooltipRef.current,
        { opacity: 0, scale: 0.9, y: -6 },
        { opacity: 1, scale: 1, y: 0, duration: 0.2, ease: 'back.out(1.2)' }
      );
    }
  }, [hoveredPoint]);

  // 获取合并后的折线图数据与计算
  const getRenderData = () => {
    const historyA = runDetailA?.metrics_history || [];
    const historyB = runDetailB?.metrics_history || [];

    if (historyA.length === 0 && historyB.length === 0) {
      return { historyA: [], historyB: [], maxEpoch: 5, maxVal: 1.0, getX: () => 40, getY: () => 140 };
    }

    // 提取最大 Epoch
    const epochsA = historyA.map(h => h.epoch);
    const epochsB = historyB.map(h => h.epoch);
    const maxEpoch = Math.max(...epochsA, ...epochsB, 5);

    // 提取对应指标的最大值
    const getMetricVal = (pt) => {
      if (metricType === 'loss') return pt.loss;
      if (metricType === 'accuracy') return pt.accuracy;
      return pt.val_accuracy || 0;
    };

    const valsA = historyA.map(getMetricVal);
    const valsB = historyB.map(getMetricVal);
    let maxVal = Math.max(...valsA, ...valsB, metricType === 'loss' ? 1.0 : 100);

    // 预留 10% 顶部间距，准确率百分比图固定最大值为 100
    if (metricType !== 'loss') {
      maxVal = 100;
    } else {
      maxVal = maxVal * 1.1;
    }

    const getX = (epoch) => 50 + (maxEpoch > 1 ? ((epoch - 1) / (maxEpoch - 1)) * 320 : 160);
    const getY = (val) => 140 - (maxVal > 0 ? (val / maxVal) * 110 : 0);

    return { historyA, historyB, maxEpoch, maxVal, getX, getY, getMetricVal };
  };

  const { historyA, historyB, maxEpoch, maxVal, getX, getY, getMetricVal } = getRenderData();

  // 贝塞尔曲线插值生成路径
  const getBezierPath = (history, valGetter, yGetter) => {
    if (!history || history.length === 0) return '';
    let path = `M ${getX(history[0].epoch)} ${yGetter(valGetter(history[0]))}`;
    for (let i = 1; i < history.length; i++) {
      const prev = history[i - 1];
      const curr = history[i];
      const prevX = getX(prev.epoch);
      const prevY = yGetter(valGetter(prev));
      const currX = getX(curr.epoch);
      const currY = yGetter(valGetter(curr));
      const dx = (currX - prevX) / 2;
      path += ` C ${prevX + dx} ${prevY}, ${currX - dx} ${currY}, ${currX} ${currY}`;
    }
    return path;
  };

  const pathA = getBezierPath(historyA, getMetricVal, getY);
  const pathB = getBezierPath(historyB, getMetricVal, getY);

  // 主题自适应样式定义
  const isDark = theme === 'dark';
  const colorCyan = isDark ? '#00f6ff' : '#0891b2';
  const colorRose = isDark ? '#d946ef' : '#db2777';
  const colorText = isDark ? 'rgba(255, 255, 255, 0.4)' : 'rgba(0, 0, 0, 0.6)';
  const colorAxis = isDark ? 'rgba(255, 255, 255, 0.15)' : 'rgba(0, 0, 0, 0.15)';
  const colorGrid = isDark ? 'rgba(255, 255, 255, 0.02)' : 'rgba(0, 0, 0, 0.02)';
  const colorSubGrid = isDark ? 'rgba(16, 185, 129, 0.06)' : 'rgba(8, 145, 178, 0.04)';
  const colorCardBg = isDark ? 'rgba(10, 16, 30, 0.6)' : 'rgba(255, 255, 255, 0.8)';
  const colorBorder = isDark ? 'rgba(255, 255, 255, 0.08)' : 'rgba(0, 0, 0, 0.08)';

  return (
    <div ref={containerRef} className="runs-dashboard-wrapper" style={{ marginTop: '24px', width: '100%' }}>
      <div className="double-bezel-outer runs-dashboard-card" style={{ width: '100%' }}>
        <div className="double-bezel-inner" style={{ padding: '20px', background: colorCardBg, border: `1px solid ${colorBorder}` }}>

          {/* 标题大区 */}
          <div className="flex-row justify-between align-center" style={{ borderBottom: `1px solid ${colorBorder}`, paddingBottom: '12px', marginBottom: '16px' }}>
            <div className="flex-row align-center gap-10">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke={isDark ? 'var(--accent-color)' : '#0891b2'} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" className="glow-icon">
                <path d="M3 3v18h18" />
                <path d="m19 9-5 5-4-4-3 3" />
              </svg>
              <h4 style={{ margin: 0, fontSize: '15px', fontWeight: 'bold', color: isDark ? '#fff' : '#0f172a', letterSpacing: '0.5px' }}>
                历史训练 Runs 梯度与 Loss 对比大盘
              </h4>
            </div>

            {/* 指标选择 TAB */}
            <div className="tab-select-container" style={{ margin: 0, height: '28px' }}>
              <button
                type="button"
                onClick={() => setMetricType('loss')}
                className={`tab-select-btn ${metricType === 'loss' ? 'active' : ''}`}
                style={{ padding: '0 12px', fontSize: '11px', height: '24px' }}
              >
                收敛损失 (Loss)
              </button>
              <button
                type="button"
                onClick={() => setMetricType('accuracy')}
                className={`tab-select-btn ${metricType === 'accuracy' ? 'active' : ''}`}
                style={{ padding: '0 12px', fontSize: '11px', height: '24px' }}
              >
                训练准确率 (Train Acc)
              </button>
              <button
                type="button"
                onClick={() => setMetricType('val_accuracy')}
                className={`tab-select-btn ${metricType === 'val_accuracy' ? 'active' : ''}`}
                style={{ padding: '0 12px', fontSize: '11px', height: '24px' }}
              >
                验证准确率 (Val Acc)
              </button>
            </div>
          </div>

          {/* 对比选择区域 */}
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '20px', marginBottom: '16px' }}>
            {/* Run A 选择 */}
            <div className="flex-column gap-6">
              <label style={{ fontSize: '11px', color: colorCyan, fontWeight: 'bold', display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: colorCyan, display: 'inline-block', boxShadow: isDark ? `0 0 6px ${colorCyan}` : 'none' }} />
                对比源 Run A (基础指标线)
              </label>
              <select
                value={selectedRunIdA}
                onChange={(e) => setSelectedRunIdA(e.target.value)}
                className="input-field model-select"
                style={{ fontSize: '12px', borderColor: `${colorCyan}44`, background: isDark ? 'rgba(0,0,0,0.3)' : '#fff' }}
              >
                <option value="" disabled>-- 选择微调 Run A --</option>
                {runsList.map((run) => (
                  <option key={run.task_id} value={run.task_id}>
                    {`[${run.completed_at?.substring(5, 16) || '未知时间'}] ${run.backbone} - ${run.task_type === 'classification' ? '分类' : run.task_type === 'detection' ? '检测' : '分割'} (${run.status === 'completed' ? '成功' : '失败'})`}
                  </option>
                ))}
              </select>
            </div>

            {/* Run B 选择 */}
            <div className="flex-column gap-6">
              <label style={{ fontSize: '11px', color: colorRose, fontWeight: 'bold', display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: colorRose, display: 'inline-block', boxShadow: isDark ? `0 0 6px ${colorRose}` : 'none' }} />
                对比源 Run B (重叠对比线)
              </label>
              <select
                value={selectedRunIdB}
                onChange={(e) => setSelectedRunIdB(e.target.value)}
                className="input-field model-select"
                style={{ fontSize: '12px', borderColor: `${colorRose}44`, background: isDark ? 'rgba(0,0,0,0.3)' : '#fff' }}
              >
                <option value="">-- 选择微调 Run B (可选对照组) --</option>
                {runsList.filter(r => r.task_id !== selectedRunIdA).map((run) => (
                  <option key={run.task_id} value={run.task_id}>
                    {`[${run.completed_at?.substring(5, 16) || '未知时间'}] ${run.backbone} - ${run.task_type === 'classification' ? '分类' : run.task_type === 'detection' ? '检测' : '分割'} (${run.status === 'completed' ? '成功' : '失败'})`}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* SVG 示波对比折线图 */}
          <div style={{ position: 'relative', width: '100%', minHeight: '170px', padding: '10px 0', border: `1px solid ${colorBorder}`, borderRadius: '8px', background: isDark ? 'rgba(0,0,0,0.2)' : 'rgba(255,255,255,0.4)', overflow: 'hidden' }}>

            {historyA.length === 0 && historyB.length === 0 ? (
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: '150px', gap: '8px', color: colorText, fontSize: '12px' }}>
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ opacity: 0.6 }}>
                  <path d="M3 3v18h18" />
                  <path d="M18.7 8l-5.1 5.2-2.8-2.7L7 14.3" />
                </svg>
                <span>请在上方选择有效的历史训练 Runs 进行指标对比分析</span>
              </div>
            ) : (
              <div style={{ position: 'relative', width: '100%', height: '100%' }}>
                <svg viewBox="0 0 400 160" style={{ width: '100%', height: '100%', display: 'block' }}>
                  <defs>
                    <pattern id="compare-scope-grid" width="20" height="20" patternUnits="userSpaceOnUse">
                      <path d="M 20 0 L 0 0 0 20" fill="none" stroke={colorGrid} strokeWidth="0.5" />
                    </pattern>
                    <pattern id="compare-scope-grid-sub" width="100" height="100" patternUnits="userSpaceOnUse">
                      <rect width="100" height="100" fill="none" />
                      <path d="M 100 0 L 0 0 0 100" fill="none" stroke={colorSubGrid} strokeWidth="0.8" />
                    </pattern>

                    {/* 发光霓虹滤镜 */}
                    <filter id="neon-compare-cyan" x="-20%" y="-20%" width="140%" height="140%">
                      <feGaussianBlur in="SourceGraphic" stdDeviation="2" result="blur" />
                      <feMerge>
                        <feMergeNode in="blur" />
                        <feMergeNode in="SourceGraphic" />
                      </feMerge>
                    </filter>
                    <filter id="neon-compare-rose" x="-20%" y="-20%" width="140%" height="140%">
                      <feGaussianBlur in="SourceGraphic" stdDeviation="2" result="blur" />
                      <feMerge>
                        <feMergeNode in="blur" />
                        <feMergeNode in="SourceGraphic" />
                      </feMerge>
                    </filter>
                  </defs>

                  {/* 网格背景 */}
                  <rect x="50" y="20" width="320" height="120" fill="url(#compare-scope-grid)" />
                  <rect x="50" y="20" width="320" height="120" fill="url(#compare-scope-grid-sub)" />

                  {/* 刻度线与基准线 */}
                  <line x1="50" y1="20" x2="370" y2="20" stroke={colorAxis} strokeDasharray="3,3" />
                  <line x1="50" y1="80" x2="370" y2="80" stroke={colorAxis} strokeDasharray="3,3" />
                  <line x1="50" y1="140" x2="370" y2="140" stroke={colorAxis} strokeWidth="1.2" />
                  <line x1="50" y1="20" x2="50" y2="140" stroke={colorAxis} strokeWidth="1.2" />

                  {/* Y轴指标刻度 */}
                  <text x="44" y="24" fill={colorText} fontSize="9" textAnchor="end" fontWeight="bold">
                    {metricType === 'loss' ? maxVal.toFixed(2) : '100%'}
                  </text>
                  <text x="44" y="84" fill={colorText} fontSize="9" textAnchor="end">
                    {metricType === 'loss' ? (maxVal / 2).toFixed(2) : '50%'}
                  </text>
                  <text x="44" y="144" fill={colorText} fontSize="9" textAnchor="end">0%</text>

                  {/* X轴 Epoch 刻度 */}
                  {(() => {
                    const steps = Math.min(maxEpoch, 8);
                    const epochNodes = [];
                    for (let i = 1; i <= steps; i++) {
                      const ep = Math.round(1 + ((maxEpoch - 1) / (steps - 1)) * (i - 1));
                      if (!epochNodes.includes(ep)) epochNodes.push(ep);
                    }
                    return epochNodes.map((ep) => (
                      <text key={ep} x={getX(ep)} y="153" fill={colorText} fontSize="8" textAnchor="middle">
                        Ep.{ep}
                      </text>
                    ));
                  })()}

                  {/* Hover 垂直指示虚线 */}
                  {hoveredPoint && (
                    <line
                      x1={(hoveredPoint.pixelX / 400) * 400}
                      y1="20"
                      x2={(hoveredPoint.pixelX / 400) * 400}
                      y2="140"
                      stroke={isDark ? 'rgba(6, 185, 212, 0.4)' : 'rgba(8, 145, 178, 0.3)'}
                      strokeWidth="1.2"
                      strokeDasharray="2,2"
                    />
                  )}

                  {/* Run A 贝塞尔对比曲线 (亮青色) */}
                  {historyA.length > 0 && (
                    <path
                      d={pathA}
                      fill="none"
                      stroke={colorCyan}
                      strokeWidth="2.5"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      filter={isDark ? 'url(#neon-compare-cyan)' : 'none'}
                    />
                  )}

                  {/* Run B 贝塞尔对比曲线 (玫瑰粉红) */}
                  {historyB.length > 0 && (
                    <path
                      d={pathB}
                      fill="none"
                      stroke={colorRose}
                      strokeWidth="2.5"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      filter={isDark ? 'url(#neon-compare-rose)' : 'none'}
                    />
                  )}

                  {/* 曲线上的小圆球锚点 */}
                  {historyA.map((pt) => (
                    <circle
                      key={`ptA-${pt.epoch}`}
                      cx={getX(pt.epoch)}
                      cy={getY(getMetricVal(pt))}
                      r="3.5"
                      fill={colorCyan}
                      stroke={isDark ? '#020305' : '#fff'}
                      strokeWidth="1"
                    />
                  ))}
                  {historyB.map((pt) => (
                    <circle
                      key={`ptB-${pt.epoch}`}
                      cx={getX(pt.epoch)}
                      cy={getY(getMetricVal(pt))}
                      r="3.5"
                      fill={colorRose}
                      stroke={isDark ? '#020305' : '#fff'}
                      strokeWidth="1"
                    />
                  ))}

                  {/* 悬停事件感应器 (透明竖向矩形柱子) */}
                  {Array.from({ length: maxEpoch }).map((_, idx) => {
                    const ep = idx + 1;
                    const px = getX(ep);

                    const ptA = historyA.find(p => p.epoch === ep);
                    const ptB = historyB.find(p => p.epoch === ep);

                    if (!ptA && !ptB) return null;

                    return (
                      <rect
                        key={`compare-hit-${ep}`}
                        x={px - 15}
                        y="20"
                        width="30"
                        height="120"
                        fill="transparent"
                        style={{ cursor: 'pointer' }}
                        onMouseEnter={() => {
                          setHoveredPoint({
                            epoch: ep,
                            valA: ptA ? getMetricVal(ptA) : null,
                            valB: ptB ? getMetricVal(ptB) : null,
                            pixelX: px
                          });
                        }}
                        onMouseLeave={() => setHoveredPoint(null)}
                      />
                    );
                  })}
                </svg>

                {/* 浮动对比详情卡气泡 Tooltip */}
                {hoveredPoint && (
                  <div
                    ref={tooltipRef}
                    className="scope-tooltip-card"
                    style={{
                      position: 'absolute',
                      left: `${(hoveredPoint.pixelX / 400) * 100}%`,
                      top: '8px',
                      transform: 'translateX(-50%)',
                      pointerEvents: 'none',
                      zIndex: 100,
                      background: isDark ? 'rgba(10, 16, 30, 0.95)' : 'rgba(255, 255, 255, 0.98)',
                      backdropFilter: 'blur(8px)',
                      border: `1px solid ${colorBorder}`,
                      borderRadius: '6px',
                      padding: '8px 12px',
                      boxShadow: isDark
                        ? '0 4px 16px rgba(0,0,0,0.6), 0 0 10px rgba(6,185,212,0.2)'
                        : '0 4px 12px rgba(0,0,0,0.15)',
                      minWidth: '120px',
                      fontFamily: '"Outfit", "Inter", sans-serif',
                      color: isDark ? '#fff' : '#0f172a'
                    }}
                  >
                    <div style={{ fontSize: '9px', color: colorText, marginBottom: '4px', textAlign: 'center', fontWeight: 'bold', letterSpacing: '0.5px' }}>
                      EPOCH {hoveredPoint.epoch}
                    </div>
                    <div style={{ height: '1px', background: colorBorder, margin: '4px 0' }}></div>

                    <div style={{ display: 'flex', justifyContent: 'space-between', gap: '10px', fontSize: '10px', margin: '3px 0' }}>
                      <span style={{ color: colorCyan, fontWeight: '600' }}>● Run A:</span>
                      <span style={{ fontWeight: 'bold' }}>
                        {hoveredPoint.valA !== null
                          ? metricType === 'loss' ? hoveredPoint.valA.toFixed(4) : `${hoveredPoint.valA.toFixed(2)}%`
                          : '无数据'}
                      </span>
                    </div>

                    {selectedRunIdB && (
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: '10px', fontSize: '10px', margin: '3px 0' }}>
                        <span style={{ color: colorRose, fontWeight: '600' }}>● Run B:</span>
                        <span style={{ fontWeight: 'bold' }}>
                          {hoveredPoint.valB !== null
                            ? metricType === 'loss' ? hoveredPoint.valB.toFixed(4) : `${hoveredPoint.valB.toFixed(2)}%`
                            : '无数据'}
                        </span>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* 底部详细信息看板对比 */}
          {(runDetailA || runDetailB) && (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '20px', marginTop: '16px' }}>
              {/* Run A 统计 */}
              {runDetailA ? (
                <div style={{ padding: '12px', borderRadius: '8px', border: `1px solid ${colorCyan}33`, background: isDark ? 'rgba(255,255,255,0.01)' : 'rgba(0,0,0,0.01)' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '8px' }}>
                    <span style={{ fontSize: '11px', color: colorText }}>架构骨架: <b>{runDetailA.backbone}</b></span>
                    <span style={{ fontSize: '10px', padding: '1px 6px', borderRadius: '10px', background: runDetailA.status === 'completed' ? 'rgba(16,185,129,0.15)' : 'rgba(239,68,68,0.15)', color: runDetailA.status === 'completed' ? '#34d399' : '#f87171', fontWeight: 'bold' }}>
                      {runDetailA.status === 'completed' ? '成功' : '失败'}
                    </span>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '6px', fontSize: '11px' }}>
                    <div style={{ background: isDark ? 'rgba(255,255,255,0.02)' : '#fff', padding: '6px', borderRadius: '4px', border: `1px solid ${colorBorder}` }}>
                      <span style={{ color: colorText, fontSize: '9px' }}>总 Epochs</span>
                      <div style={{ fontSize: '13px', fontWeight: 'bold', marginTop: '2px', color: isDark ? '#fff' : '#000' }}>
                        {runDetailA.metrics_history?.length || 0}
                      </div>
                    </div>
                    <div style={{ background: isDark ? 'rgba(255,255,255,0.02)' : '#fff', padding: '6px', borderRadius: '4px', border: `1px solid ${colorBorder}` }}>
                      <span style={{ color: colorText, fontSize: '9px' }}>最优准确率</span>
                      <div style={{ fontSize: '13px', fontWeight: 'bold', color: '#34d399', marginTop: '2px' }}>
                        {runDetailA.metrics_history && runDetailA.metrics_history.length > 0
                          ? Math.max(...runDetailA.metrics_history.map(m => m.accuracy)).toFixed(1) + '%'
                          : '0.0%'}
                      </div>
                    </div>
                    <div style={{ background: isDark ? 'rgba(255,255,255,0.02)' : '#fff', padding: '6px', borderRadius: '4px', border: `1px solid ${colorBorder}` }}>
                      <span style={{ color: colorText, fontSize: '9px' }}>收敛极小 Loss</span>
                      <div style={{ fontSize: '13px', fontWeight: 'bold', color: '#06b6d4', marginTop: '2px' }}>
                        {runDetailA.metrics_history && runDetailA.metrics_history.length > 0
                          ? Math.min(...runDetailA.metrics_history.map(m => m.loss)).toFixed(4)
                          : '0.0000'}
                      </div>
                    </div>
                  </div>
                  <div style={{ fontSize: '9px', color: colorText, marginTop: '8px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={runDetailA.save_path}>
                    📂 存储: {runDetailA.save_path || '无'}
                  </div>
                </div>
              ) : (
                <div style={{ border: `1px dashed ${colorBorder}`, borderRadius: '8px', display: 'flex', alignItems: 'center', justifyContent: 'center', height: '90px', fontSize: '11px', color: colorText }}>
                  未加载 Run A 信息
                </div>
              )}

              {/* Run B 统计 */}
              {runDetailB ? (
                <div style={{ padding: '12px', borderRadius: '8px', border: `1px solid ${colorRose}33`, background: isDark ? 'rgba(255,255,255,0.01)' : 'rgba(0,0,0,0.01)' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '8px' }}>
                    <span style={{ fontSize: '11px', color: colorText }}>架构骨架: <b>{runDetailB.backbone}</b></span>
                    <span style={{ fontSize: '10px', padding: '1px 6px', borderRadius: '10px', background: runDetailB.status === 'completed' ? 'rgba(16,185,129,0.15)' : 'rgba(239,68,68,0.15)', color: runDetailB.status === 'completed' ? '#34d399' : '#f87171', fontWeight: 'bold' }}>
                      {runDetailB.status === 'completed' ? '成功' : '失败'}
                    </span>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '6px', fontSize: '11px' }}>
                    <div style={{ background: isDark ? 'rgba(255,255,255,0.02)' : '#fff', padding: '6px', borderRadius: '4px', border: `1px solid ${colorBorder}` }}>
                      <span style={{ color: colorText, fontSize: '9px' }}>总 Epochs</span>
                      <div style={{ fontSize: '13px', fontWeight: 'bold', marginTop: '2px', color: isDark ? '#fff' : '#000' }}>
                        {runDetailB.metrics_history?.length || 0}
                      </div>
                    </div>
                    <div style={{ background: isDark ? 'rgba(255,255,255,0.02)' : '#fff', padding: '6px', borderRadius: '4px', border: `1px solid ${colorBorder}` }}>
                      <span style={{ color: colorText, fontSize: '9px' }}>最优准确率</span>
                      <div style={{ fontSize: '13px', fontWeight: 'bold', color: '#34d399', marginTop: '2px' }}>
                        {runDetailB.metrics_history && runDetailB.metrics_history.length > 0
                          ? Math.max(...runDetailB.metrics_history.map(m => m.accuracy)).toFixed(1) + '%'
                          : '0.0%'}
                      </div>
                    </div>
                    <div style={{ background: isDark ? 'rgba(255,255,255,0.02)' : '#fff', padding: '6px', borderRadius: '4px', border: `1px solid ${colorBorder}` }}>
                      <span style={{ color: colorText, fontSize: '9px' }}>收敛极小 Loss</span>
                      <div style={{ fontSize: '13px', fontWeight: 'bold', color: '#06b6d4', marginTop: '2px' }}>
                        {runDetailB.metrics_history && runDetailB.metrics_history.length > 0
                          ? Math.min(...runDetailB.metrics_history.map(m => m.loss)).toFixed(4)
                          : '0.0000'}
                      </div>
                    </div>
                  </div>
                  <div style={{ fontSize: '9px', color: colorText, marginTop: '8px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={runDetailB.save_path}>
                    📂 存储: {runDetailB.save_path || '无'}
                  </div>
                </div>
              ) : (
                <div style={{ border: `1px dashed ${colorBorder}`, borderRadius: '8px', display: 'flex', alignItems: 'center', justifyContent: 'center', height: '90px', fontSize: '11px', color: colorText }}>
                  选择对照组 Run B 后即可在此对比汇总成效
                </div>
              )}
            </div>
          )}

        </div>
      </div>
    </div>
  );
}
