import React, { useState, useEffect, useRef } from 'react';
import { apiService } from '../services/api';
import { gsap } from 'gsap';

export default function ArchiveDashboard({ showToast, showAlert, showConfirm }) {
  // 表单状态
  const [path, setPath] = useState('');
  const [retentionDays, setRetentionDays] = useState(30);
  const [blurThreshold, setBlurThreshold] = useState('');
  const [duplicateThreshold, setDuplicateThreshold] = useState('');

  // 任务执行状态
  const [currentTaskId, setCurrentTaskId] = useState(null);
  const [taskStatus, setTaskStatus] = useState(null); // cleaning, auditing, completed, failed
  const [progress, setProgress] = useState(0);
  const [statusMessage, setStatusMessage] = useState('');
  
  // 最终的报告数据
  const [reportData, setReportData] = useState(null);
  const [hoveredPoint, setHoveredPoint] = useState(null);

  const pollIntervalRef = useRef(null);
  const statsContainerRef = useRef(null);
  const scatterSvgRef = useRef(null);

  // 载入最近一次历史归档审计数据
  const loadLatestReport = async () => {
    try {
      const data = await apiService.getLatestAuditReport();
      if (data && data.stats && data.stats.total_checked > 0) {
        setReportData(data);
      }
    } catch (err) {
      console.error("加载审计报告失败:", err);
    }
  };

  useEffect(() => {
    loadLatestReport();
    return () => {
      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
    };
  }, []);

  // 轮询任务进度
  const startPollingStatus = (taskId) => {
    if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
    
    pollIntervalRef.current = setInterval(async () => {
      try {
        const status = await apiService.getAuditStatus(taskId);
        setTaskStatus(status.status);
        setProgress(status.progress);
        setStatusMessage(status.message);

        if (status.status === 'completed') {
          clearInterval(pollIntervalRef.current);
          pollIntervalRef.current = null;
          setCurrentTaskId(null);
          showToast("数据清洗与健康审计 Pipeline 执行成功！", "success");
          // 重新载入最新报告
          loadLatestReport();
        } else if (status.status === 'failed') {
          clearInterval(pollIntervalRef.current);
          pollIntervalRef.current = null;
          setCurrentTaskId(null);
          showToast(`Pipeline 执行异常终止: ${status.message}`, "error");
        }
      } catch (err) {
        console.error("获取任务进度失败:", err);
      }
    }, 1500);
  };

  // 触发归档审计
  const handleStartAudit = async (e) => {
    e.preventDefault();
    if (currentTaskId) {
      showToast("已有审计任务正在后台执行中，请耐心等待...", "warning");
      return;
    }

    showConfirm(
      "启动数据资产清洗归档 Pipeline",
      "该操作将彻底物理删除过期、被 discarded 的数据文件，并对当前资产库实施全量 BK-Tree 去重、模糊度及香农熵评估，可能耗时较长。是否继续？",
      async () => {
        try {
          const bThresh = blurThreshold !== '' ? parseFloat(blurThreshold) : null;
          const dThresh = duplicateThreshold !== '' ? parseInt(duplicateThreshold) : null;

          const res = await apiService.startAuditPipeline(path, retentionDays, bThresh, dThresh);
          if (res.success) {
            setCurrentTaskId(res.task_id);
            setTaskStatus('cleaning');
            setProgress(5);
            setStatusMessage("任务已提交至后台，准备运行...");
            showToast("归档审计任务已成功提交", "info");
            startPollingStatus(res.success ? res.task_id : null);
          }
        } catch (err) {
          showToast(`启动 Pipeline 失败: ${err.message}`, "error");
        }
      }
    );
  };

  // 报告数据改变时，触发散点入场动画
  useEffect(() => {
    if (reportData && reportData.report_data && reportData.report_data.length > 0) {
      // 这里的 GSAP Stagger 可以实现极佳的赛博朋克风小点生长动画
      gsap.fromTo(".scatter-dot", 
        { scale: 0, opacity: 0 },
        { 
          scale: 1, 
          opacity: 0.8, 
          duration: 0.6, 
          stagger: {
            amount: 0.5,
            grid: "auto",
            from: "center"
          },
          ease: "back.out(1.7)"
        }
      );

      gsap.fromTo(".hud-stats-card",
        { y: 20, opacity: 0 },
        { y: 0, opacity: 1, duration: 0.4, stagger: 0.08, ease: "power2.out" }
      );
    }
  }, [reportData]);

  // 计算 SVG 散点图的映射坐标
  // 模糊度 X 轴通常数值跨度巨大 (拉普拉斯方差可达 1000+)，我们使用 log10(x + 1) 进行压缩
  // 香农熵 Y 轴数值在 0 到 8 之间
  const renderScatterPlot = () => {
    if (!reportData || !reportData.report_data || reportData.report_data.length === 0) return null;

    const data = reportData.report_data;
    const width = 800;
    const height = 450;
    const padding = { top: 40, right: 40, bottom: 50, left: 60 };

    // 计算 X 的极值（使用 log 压缩）
    const logValues = data.map(d => Math.log10(d.blurriness + 1));
    const minX = 0;
    const maxX = Math.max(...logValues, 3.5); // 至少到 log10(3000)

    // 计算 Y 的极值
    const minY = 0;
    const maxY = 8.5; // 香农熵上限是 8 左右

    const xScale = (val) => {
      const logV = Math.log10(val + 1);
      return padding.left + ((logV - minX) / (maxX - minX)) * (width - padding.left - padding.right);
    };

    const yScale = (val) => {
      return height - padding.bottom - ((val - minY) / (maxY - minY)) * (height - padding.top - padding.bottom);
    };

    // 刻度线
    const xTicks = [0, 1, 2, 3, 4]; // 代表原始值 0, 9, 99, 999, 9999
    const yTicks = [0, 2, 4, 6, 8];

    return (
      <div className="relative w-full overflow-hidden glass-panel scatter-container" style={{ background: '#07090e', border: '1px solid rgba(0, 246, 255, 0.15)', borderRadius: '12px', padding: '20px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '15px' }}>
          <h3 style={{ margin: 0, fontSize: '1.05rem', color: '#00f6ff', textShadow: '0 0 10px rgba(0,246,255,0.4)', fontFamily: 'Orbitron, sans-serif', letterSpacing: '1px' }}>
            IMAGE COMPLEXITY & BLURRINESS DOUBLE-AXIS MAP
          </h3>
          <span style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.4)' }}>
            横轴：对数压缩模糊度(Var) | 纵轴：特征香农熵(Entropy)
          </span>
        </div>

        <svg ref={scatterSvgRef} width="100%" height={height} viewBox={`0 0 ${width} ${height}`} style={{ overflow: 'visible' }}>
          {/* 网格背景 */}
          {xTicks.map((t, i) => {
            const xVal = Math.pow(10, t) - 1;
            const x = xScale(xVal);
            return (
              <g key={`x-grid-${i}`}>
                <line x1={x} y1={padding.top} x2={x} y2={height - padding.bottom} stroke="rgba(255,255,255,0.04)" strokeDasharray="3,3" />
                <text x={x} y={height - padding.bottom + 20} fill="rgba(255,255,255,0.4)" fontSize="10" textAnchor="middle">
                  {Math.round(xVal)}
                </text>
              </g>
            );
          })}

          {yTicks.map((t, i) => {
            const y = yScale(t);
            return (
              <g key={`y-grid-${i}`}>
                <line x1={padding.left} y1={y} x2={width - padding.right} y2={y} stroke="rgba(255,255,255,0.04)" strokeDasharray="3,3" />
                <text x={padding.left - 15} y={y + 4} fill="rgba(255,255,255,0.4)" fontSize="10" textAnchor="end">
                  {t}
                </text>
              </g>
            );
          })}

          {/* 轴线 */}
          <line x1={padding.left} y1={height - padding.bottom} x2={width - padding.right} y2={height - padding.bottom} stroke="rgba(0, 246, 255, 0.3)" strokeWidth="1.5" />
          <line x1={padding.left} y1={padding.top} x2={padding.left} y2={height - padding.bottom} stroke="rgba(0, 246, 255, 0.3)" strokeWidth="1.5" />

          {/* 轴名称 */}
          <text x={width / 2} y={height - 10} fill="rgba(0, 246, 255, 0.7)" fontSize="11" textAnchor="middle" letterSpacing="1">
            BLURRINESS VARIANCE (LAPLACIAN VAR) →
          </text>
          <text x={18} y={height / 2} fill="rgba(0, 246, 255, 0.7)" fontSize="11" textAnchor="middle" transform={`rotate(-90 18 ${height/2})`} letterSpacing="1">
            SHANNON ENTROPY (COMPLEXITY) →
          </text>

          {/* 绘制数据点 */}
          {data.map((pt, idx) => {
            const cx = xScale(pt.blurriness);
            const cy = yScale(pt.entropy);

            // 配色逻辑
            let color = '#00F6FF'; // 正常点 - 青色/冰蓝
            let shadowColor = 'rgba(0, 246, 255, 0.4)';
            if (pt.is_duplicate) {
              color = '#FF3E6C'; // 重复图片 - 霓虹红
              shadowColor = 'rgba(255, 62, 108, 0.5)';
            } else if (pt.is_blurry) {
              color = '#FF8C00'; // 模糊图片 - 霓虹橙
              shadowColor = 'rgba(255, 140, 0, 0.5)';
            }

            const isHovered = hoveredPoint && hoveredPoint.id === pt.id;

            return (
              <circle
                key={`dot-${pt.id}-${idx}`}
                className="scatter-dot"
                cx={cx}
                cy={cy}
                r={isHovered ? 8 : 5}
                fill={color}
                opacity={isHovered ? 1.0 : 0.75}
                style={{
                  cursor: 'pointer',
                  filter: isHovered ? `drop-shadow(0 0 8px ${color})` : 'none',
                  transition: 'r 0.2s ease, opacity 0.2s ease, filter 0.2s ease',
                  transformOrigin: `${cx}px ${cy}px`
                }}
                onMouseEnter={() => setHoveredPoint(pt)}
                onMouseLeave={() => setHoveredPoint(null)}
              />
            );
          })}
        </svg>

        {/* 悬浮 Tooltip 浮窗 */}
        {hoveredPoint && (
          <div className="absolute glass-panel" style={{
            left: `${xScale(hoveredPoint.blurriness) - 30}px`,
            top: `${yScale(hoveredPoint.entropy) - 120}px`,
            background: 'rgba(5, 8, 15, 0.95)',
            border: '1px solid rgba(0, 246, 255, 0.4)',
            borderRadius: '6px',
            padding: '10px',
            pointerEvents: 'none',
            zIndex: 10,
            width: '260px',
            boxShadow: '0 0 15px rgba(0, 246, 255, 0.2)'
          }}>
            <div style={{ fontWeight: 'bold', fontSize: '0.8rem', color: '#fff', marginBottom: '5px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {hoveredPoint.filename}
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.75rem', color: '#cbd5e1' }}>
              <span>模糊度 (Var):</span>
              <span style={{ fontFamily: 'monospace', color: hoveredPoint.is_blurry ? '#FF8C00' : '#00F6FF' }}>
                {hoveredPoint.blurriness} {hoveredPoint.is_blurry ? '(模糊)' : ''}
              </span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.75rem', color: '#cbd5e1', marginTop: '3px' }}>
              <span>香农熵 (复杂度):</span>
              <span style={{ fontFamily: 'monospace', color: '#10B981' }}>{hoveredPoint.entropy}</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.75rem', color: '#cbd5e1', marginTop: '3px' }}>
              <span>资产状态:</span>
              <span style={{
                color: hoveredPoint.is_duplicate ? '#FF3E6C' : (hoveredPoint.is_blurry ? '#FF8C00' : '#00F6FF'),
                fontWeight: 'bold'
              }}>
                {hoveredPoint.is_duplicate ? `重复 (与 ID:${hoveredPoint.duplicate_with} 相似)` : (hoveredPoint.is_blurry ? '低清晰度' : '健康/独特')}
              </span>
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="archive-dashboard-container" style={{ display: 'flex', flexDirection: 'column', gap: '20px', padding: '10px 0' }}>
      
      {/* 顶部标题与描述栏 */}
      <div className="glass-panel crawler-title-sec" style={{ position: 'relative', overflow: 'hidden' }}>
        <div style={{ position: 'absolute', top: 0, right: 0, bottom: 0, width: '30%', background: 'linear-gradient(90deg, transparent, rgba(0, 246, 255, 0.04))', pointerEvents: 'none' }} />
        <h2 style={{ margin: 0, fontSize: '1.25rem', display: 'flex', alignItems: 'center', gap: '10px', color: '#00f6ff', textShadow: '0 0 10px rgba(0,246,255,0.2)' }}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>
          </g>
          数据资产一键清洗归档 Pipeline
        </h2>
        <p className="crawler-desc" style={{ margin: '8px 0 0 0', fontSize: '0.85rem', color: 'rgba(255,255,255,0.6)' }}>
          自动化串接【数据物理过期清理】→【BK-Tree 高维感知指纹去重】→【拉普拉斯模糊校验】→【香农熵复杂度评估】。保障高算力微调只消费最具独特性、最高清的优质数据资产。
        </p>
      </div>

      {/* 参数输入与启动模块 */}
      <div className="glass-panel" style={{ padding: '20px' }}>
        <h3 style={{ margin: '0 0 15px 0', fontSize: '0.95rem', color: '#cbd5e1', letterSpacing: '0.5px' }}>
          PIPELINE CONFIGURATION & TRIGGERS
        </h3>
        
        <form onSubmit={handleStartAudit} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '15px', alignItems: 'end' }}>
          <div>
            <label className="input-label" style={{ display: 'block', fontSize: '0.75rem', marginBottom: '5px', color: 'rgba(255,255,255,0.5)' }}>
              目标数据集路径 (为空默认使用数据库资产)
            </label>
            <input
              type="text"
              placeholder="e.g. data/raw"
              value={path}
              onChange={(e) => setPath(e.target.value)}
              className="input-field"
              style={{ width: '100%' }}
              disabled={!!currentTaskId}
            />
          </div>

          <div>
            <label className="input-label" style={{ display: 'block', fontSize: '0.75rem', marginBottom: '5px', color: 'rgba(255,255,255,0.5)' }}>
              物理过期保留天数 (超过且废弃的文件将被物理粉碎)
            </label>
            <input
              type="number"
              min="1"
              max="365"
              value={retentionDays}
              onChange={(e) => setRetentionDays(parseInt(e.target.value) || 30)}
              className="input-field"
              style={{ width: '100%' }}
              disabled={!!currentTaskId}
            />
          </div>

          <div>
            <label className="input-label" style={{ display: 'block', fontSize: '0.75rem', marginBottom: '5px', color: 'rgba(255,255,255,0.5)' }}>
              拉普拉斯模糊阈值 (Var，为空使用全局默认值)
            </label>
            <input
              type="number"
              placeholder="默认 100.0"
              value={blurThreshold}
              onChange={(e) => setBlurThreshold(e.target.value)}
              className="input-field"
              style={{ width: '100%' }}
              disabled={!!currentTaskId}
            />
          </div>

          <div>
            <label className="input-label" style={{ display: 'block', fontSize: '0.75rem', marginBottom: '5px', color: 'rgba(255,255,255,0.5)' }}>
              去重海明距离阈值 (值越小越严格，为空使用全局默认 5)
            </label>
            <input
              type="number"
              placeholder="默认 5"
              value={duplicateThreshold}
              onChange={(e) => setDuplicateThreshold(e.target.value)}
              className="input-field"
              style={{ width: '100%' }}
              disabled={!!currentTaskId}
            />
          </div>

          <div>
            <button
              type="submit"
              className="btn-primary"
              style={{ width: '100%', padding: '10px', height: '38px', cursor: currentTaskId ? 'not-allowed' : 'pointer', background: currentTaskId ? 'rgba(255,255,255,0.05)' : 'var(--accent-color)' }}
              disabled={!!currentTaskId}
            >
              {currentTaskId ? "RUNNING PIPELINE..." : "启动清洗归档 Pipeline"}
            </button>
          </div>
        </form>
      </div>

      {/* 实时进度 HUD 展示 */}
      {currentTaskId && (
        <div className="glass-panel" style={{ padding: '20px', border: '1px solid rgba(255,140,0,0.3)', background: 'rgba(255,140,0,0.02)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
            <span style={{ fontSize: '0.8rem', color: '#FF8C00', fontWeight: 'bold' }}>
              ⚠️ PIPELINE BACKGROUND TASK RUNNING
            </span>
            <span style={{ fontSize: '0.8rem', fontFamily: 'monospace', color: '#FF8C00' }}>
              {progress}%
            </span>
          </div>

          {/* 进度条轨道 */}
          <div style={{ width: '100%', height: '6px', background: 'rgba(255,255,255,0.05)', borderRadius: '3px', overflow: 'hidden', marginBottom: '10px' }}>
            <div style={{
              width: `${progress}%`,
              height: '100%',
              background: 'linear-gradient(90deg, #FF8C00, #ffae42)',
              boxShadow: '0 0 8px #FF8C00',
              transition: 'width 0.4s ease'
            }} />
          </div>

          <p style={{ margin: 0, fontSize: '0.8rem', color: '#cbd5e1' }}>
            任务状态: <strong style={{ color: '#fff' }}>[{taskStatus}]</strong> {statusMessage}
          </p>
        </div>
      )}

      {/* 报告渲染 */}
      {reportData && (
        <>
          {/* 健康大盘 HUD 统计卡片 */}
          <div ref={statsContainerRef} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '15px' }}>
            
            <div className="glass-panel hud-stats-card" style={{ padding: '15px', position: 'relative', borderLeft: '4px solid #00F6FF' }}>
              <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.4)', letterSpacing: '0.5px' }}>TOTAL CHECKED</div>
              <div style={{ fontSize: '1.75rem', fontWeight: 'bold', fontFamily: 'Orbitron, monospace', color: '#fff', marginTop: '5px' }}>
                {reportData.stats.total_checked}
              </div>
              <div style={{ fontSize: '0.7rem', color: '#00F6FF', marginTop: '5px' }}>
                已审计的媒体文件总量
              </div>
            </div>

            <div className="glass-panel hud-stats-card" style={{ padding: '15px', position: 'relative', borderLeft: '4px solid #FF3E6C' }}>
              <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.4)', letterSpacing: '0.5px' }}>DUPLICATES FOUND</div>
              <div style={{ fontSize: '1.75rem', fontWeight: 'bold', fontFamily: 'Orbitron, monospace', color: '#FF3E6C', marginTop: '5px', textShadow: '0 0 10px rgba(255,62,108,0.2)' }}>
                {reportData.stats.duplicates_found}
              </div>
              <div style={{ fontSize: '0.7rem', color: 'rgba(255,255,255,0.4)', marginTop: '5px' }}>
                占 {reportData.stats.total_checked > 0 ? ((reportData.stats.duplicates_found / reportData.stats.total_checked) * 100).toFixed(1) : 0}% 的高维冗余资产
              </div>
            </div>

            <div className="glass-panel hud-stats-card" style={{ padding: '15px', position: 'relative', borderLeft: '4px solid #FF8C00' }}>
              <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.4)', letterSpacing: '0.5px' }}>LOW RESOLUTION (BLUR)</div>
              <div style={{ fontSize: '1.75rem', fontWeight: 'bold', fontFamily: 'Orbitron, monospace', color: '#FF8C00', marginTop: '5px', textShadow: '0 0 10px rgba(255,140,0,0.2)' }}>
                {reportData.stats.blurry_found}
              </div>
              <div style={{ fontSize: '0.7rem', color: 'rgba(255,255,255,0.4)', marginTop: '5px' }}>
                低于清晰度阈值的模糊图像
              </div>
            </div>

            <div className="glass-panel hud-stats-card" style={{ padding: '15px', position: 'relative', borderLeft: '4px solid #10B981' }}>
              <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.4)', letterSpacing: '0.5px' }}>EXPIRED CLEANED</div>
              <div style={{ fontSize: '1.75rem', fontWeight: 'bold', fontFamily: 'Orbitron, monospace', color: '#10B981', marginTop: '5px' }}>
                {reportData.stats.expired_cleaned}
              </div>
              <div style={{ fontSize: '0.7rem', color: '#10B981', marginTop: '5px' }}>
                彻底物理粉碎并回收的过期垃圾文件
              </div>
            </div>

          </div>

          {/* SVG 散点图 */}
          {renderScatterPlot()}
        </>
      )}

      {!reportData && !currentTaskId && (
        <div className="glass-panel" style={{ padding: '40px 20px', textAlign: 'center', color: 'rgba(255,255,255,0.4)' }}>
          <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" style={{ marginBottom: '15px', opacity: 0.3 }}>
            <circle cx="12" cy="12" r="10"/>
            <line x1="12" y1="8" x2="12" y2="12"/>
            <line x1="12" y1="16" x2="12.01" y2="16"/>
          </svg>
          <div style={{ fontSize: '0.9rem', color: '#fff', marginBottom: '5px' }}>系统尚无有效的资产健康审计大盘报告</div>
          <div style={{ fontSize: '0.8rem' }}>请在上方配置参数并点击【启动清洗归档 Pipeline】启动自动化数据资产健康审计。</div>
        </div>
      )}

    </div>
  );
}
