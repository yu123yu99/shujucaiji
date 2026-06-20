import { useState, useEffect, useRef, useCallback } from 'react';
import './ArchiveDashboard.css';

import { apiService } from '../services/api';
import { gsap } from 'gsap';
import { useStatus } from '../context/StatusContext';
import { useWorkflowTargetFocus } from '../hooks/useWorkflowTargetFocus';
import SystemHealthPanel from './SystemHealthPanel';
import { FileWarning, RefreshCw, Search, ShieldCheck, Trash2 } from 'lucide-react';

function formatStorageBytes(bytes = 0) {
  const safeBytes = Number.isFinite(Number(bytes)) ? Math.max(0, Number(bytes)) : 0;
  if (safeBytes === 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const unitIndex = Math.min(Math.floor(Math.log(safeBytes) / Math.log(1024)), units.length - 1);
  const value = safeBytes / (1024 ** unitIndex);
  return `${value.toFixed(value >= 10 || unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
}

export default function ArchiveDashboard() {
  const { showToast, showConfirm } = useStatus();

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
  const [integrityReport, setIntegrityReport] = useState(null);
  const [integrityLoading, setIntegrityLoading] = useState(false);
  const [integrityCleaning, setIntegrityCleaning] = useState(false);
  const [storageHygienePreview, setStorageHygienePreview] = useState(null);
  const [storageHygieneLoading, setStorageHygieneLoading] = useState(false);
  const [storageHygieneError, setStorageHygieneError] = useState('');
  const [previewPoint, setPreviewPoint] = useState(null); // 新增物理穿透预览状态

  const pollIntervalRef = useRef(null);
  const statsContainerRef = useRef(null);
  const scatterSvgRef = useRef(null);

  // 载入最近一次历史归档审计数据
  const loadLatestReport = useCallback(async () => {
    try {
      const data = await apiService.getLatestAuditReport();
      if (data && data.stats && data.stats.total_checked > 0) {
        setReportData(data);
      }
    } catch (err) {
      console.error("加载审计报告失败:", err);
    }
  }, []);

  const loadStorageIntegrity = useCallback(async () => {
    setIntegrityLoading(true);
    try {
      const data = await apiService.scanMissingImageRecords();
      setIntegrityReport(data);
    } catch (err) {
      console.error("Storage integrity scan failed:", err);
      showToast(`存储完整性扫描失败: ${err.message}`, "error");
    } finally {
      setIntegrityLoading(false);
    }
  }, [showToast]);

  const loadStorageHygienePreview = useCallback(async () => {
    setStorageHygieneLoading(true);
    setStorageHygieneError('');
    try {
      const data = await apiService.getStorageHygienePreview();
      setStorageHygienePreview(data);
    } catch (err) {
      console.error("Storage hygiene preview failed:", err);
      setStorageHygieneError(err.message || 'Failed to load storage hygiene preview');
    } finally {
      setStorageHygieneLoading(false);
    }
  }, []);

  useEffect(() => {
    loadLatestReport();
    loadStorageIntegrity();
    loadStorageHygienePreview();
    return () => {
      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
    };
  }, [loadLatestReport, loadStorageIntegrity, loadStorageHygienePreview]);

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
          loadStorageHygienePreview();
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
  const handleCleanupMissingRecords = async () => {
    const missingCount = integrityReport?.missing_count || 0;
    if (missingCount <= 0) {
      showToast("当前没有需要清理的缺失文件记录。", "info");
      return;
    }

    showConfirm(
      "清理缺失文件记录",
      `将从数据库中删除 ${missingCount} 条已找不到物理文件的图片记录，并同步删除其标注、雷达标注和锁记录。此操作不会删除任何仍存在的磁盘文件。是否继续？`,
      async () => {
        setIntegrityCleaning(true);
        try {
          const result = await apiService.cleanupMissingImageRecords(true);
          showToast(`已清理 ${result.deleted_count} 条缺失文件记录。`, "success");
          await loadStorageIntegrity();
          loadLatestReport();
          loadStorageHygienePreview();
        } catch (err) {
          showToast(`缺失文件记录清理失败: ${err.message}`, "error");
        } finally {
          setIntegrityCleaning(false);
        }
      }
    );
  };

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
      <div className="relative w-full overflow-hidden glass-panel scatter-container">
        <div className="archive-section-heading-row">
          <h3 className="archive-section-title">
            图像复杂度与模糊度分布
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
          <line x1={padding.left} y1={height - padding.bottom} x2={width - padding.right} y2={height - padding.bottom} stroke="rgba(94, 234, 212, 0.3)" strokeWidth="1.5" />
          <line x1={padding.left} y1={padding.top} x2={padding.left} y2={height - padding.bottom} stroke="rgba(94, 234, 212, 0.3)" strokeWidth="1.5" />

          {/* 轴名称 */}
          <text x={width / 2} y={height - 10} fill="rgba(94, 234, 212, 0.7)" fontSize="11" textAnchor="middle" letterSpacing="1">
            BLURRINESS VARIANCE (LAPLACIAN VAR) →
          </text>
          <text x={18} y={height / 2} fill="rgba(94, 234, 212, 0.7)" fontSize="11" textAnchor="middle" transform={`rotate(-90 18 ${height/2})`} letterSpacing="1">
            SHANNON ENTROPY (COMPLEXITY) →
          </text>

          {/* 绘制数据点 */}
          {data.map((pt, idx) => {
            const cx = xScale(pt.blurriness);
            const cy = yScale(pt.entropy);

            // 配色逻辑
            let color = '#5eead4'; // 正常点 - 青色/冰蓝
            if (pt.is_duplicate) {
              color = '#ef4444'; // 重复图片 - 霓虹红
            } else if (pt.is_blurry) {
              color = '#FF8C00'; // 模糊图片 - 霓虹橙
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
                  filter: 'none',
                  transition: 'r 0.2s ease, opacity 0.2s ease',
                  transformOrigin: `${cx}px ${cy}px`
                }}
                onMouseEnter={() => setHoveredPoint(pt)}
                onMouseLeave={() => setHoveredPoint(null)}
                onClick={() => setPreviewPoint(pt)}
              />
            );
          })}
        </svg>

        {/* 悬浮 Tooltip 浮窗 */}
        {hoveredPoint && (
          <div className="absolute glass-panel archive-scatter-tooltip" style={{
            left: `${xScale(hoveredPoint.blurriness) - 30}px`,
            top: `${yScale(hoveredPoint.entropy) - 120}px`,
            background: 'rgba(5, 8, 15, 0.95)',
            border: '1px solid rgba(94, 234, 212, 0.4)',
            borderRadius: '6px',
            padding: '10px',
            pointerEvents: 'none',
            zIndex: 10,
            width: '260px',
            boxShadow: 'var(--shadow-sm)'
          }}>
            <div style={{ fontWeight: 'bold', fontSize: '0.8rem', color: '#fff', marginBottom: '5px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {hoveredPoint.filename}
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.75rem', color: '#cbd5e1' }}>
              <span>模糊度 (Var):</span>
              <span style={{ fontFamily: 'monospace', color: hoveredPoint.is_blurry ? '#FF8C00' : '#5eead4' }}>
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
                color: hoveredPoint.is_duplicate ? '#ef4444' : (hoveredPoint.is_blurry ? '#FF8C00' : '#5eead4'),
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

  const handleRestore = async (id) => {
    try {
      await apiService.restoreImage(id);
      showToast("资产找回恢复成功！状态已设为 unlabeled", "success");
      setPreviewPoint(null);
      loadLatestReport();
    } catch (err) {
      showToast(`找回失败: ${err.message}`, "error");
    }
  };

  const handleDelete = async (id) => {
    showConfirm(
      "彻底物理粉碎数据资产",
      "⚠️ 该操作将不可逆地物理删除磁盘上的原始图片文件及所有历史标注记录，防范数据冗余。是否继续粉碎？",
      async () => {
        try {
          await apiService.deleteImage(id);
          showToast("该数据资产已成功彻底物理粉碎并回收！", "success");
          setPreviewPoint(null);
          loadLatestReport();
        } catch (err) {
          showToast(`粉碎失败: ${err.message}`, "error");
        }
      }
    );
  };

  const renderPreviewModal = () => {
    if (!previewPoint) return null;

    let stateColor = '#5eead4';
    let statusText = '健康/独特';
    if (previewPoint.is_duplicate) {
      stateColor = '#ef4444';
      statusText = `冗余重复 (相似于 ID:${previewPoint.duplicate_with})`;
    } else if (previewPoint.is_blurry) {
      stateColor = '#FF8C00';
      statusText = '低清晰度/模糊';
    }

    return (
      <div style={{
        position: 'fixed',
        top: 0, left: 0, right: 0, bottom: 0,
        backgroundColor: 'rgba(5, 8, 15, 0.85)',
        backdropFilter: 'blur(10px)',
        zIndex: 9999,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center'
      }} onClick={() => setPreviewPoint(null)}>
        <div className="glass-panel" style={{
          width: '500px',
          background: 'rgba(10, 15, 30, 0.95)',
          border: '1px solid rgba(94, 234, 212, 0.25)',
          boxShadow: 'var(--shadow-md)',
          borderRadius: '16px',
          padding: '24px',
          display: 'flex',
          flexDirection: 'column',
          gap: '20px',
          position: 'relative'
        }} onClick={e => e.stopPropagation()}>

          <button style={{
            position: 'absolute',
            top: '15px', right: '15px',
            background: 'none', border: 'none',
            color: 'rgba(255,255,255,0.4)',
            fontSize: '20px', cursor: 'pointer',
            transition: 'color 0.2s'
          }} onClick={() => setPreviewPoint(null)}>✕</button>

          <div style={{ borderBottom: '1px solid rgba(255,255,255,0.08)', paddingBottom: '10px' }}>
            <h4 style={{ margin: 0, fontSize: '1rem', color: '#5eead4', fontFamily: 'var(--font-sans)', letterSpacing: '0.02em' }}>
              资产物理穿透审计
            </h4>
            <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.4)', marginTop: '2px' }}>
              图像指纹: {previewPoint.filename} (ID: {previewPoint.id})
            </div>
          </div>

          <div style={{
            width: '100%',
            height: '240px',
            borderRadius: '8px',
            overflow: 'hidden',
            border: '2px solid rgba(255,255,255,0.05)',
            background: '#04060b',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: 'inset 0 1px 10px rgba(0,0,0,0.45)'
          }}>
            <img
              src={`/api/images/${previewPoint.id}/binary`}
              alt="Asset Preview"
              style={{
                maxWidth: '100%',
                maxHeight: '100%',
                objectFit: 'contain'
              }}
              onError={(e) => {
                e.target.src = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='100' height='100' viewBox='0 0 24 24' fill='none' stroke='rgba(255,255,255,0.2)' stroke-width='1.5'><rect x='3' y='3' width='18' height='18' rx='2'/><circle cx='8.5' cy='8.5' r='1.5'/><path d='M21 15l-5-5L5 21'/></svg>";
              }}
            />
          </div>

          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(2, 1fr)',
            gap: '12px',
            background: 'rgba(255,255,255,0.02)',
            padding: '12px',
            borderRadius: '8px',
            border: '1px solid rgba(255,255,255,0.05)'
          }}>
            <div style={{ display: 'flex', flexDirection: 'column' }}>
              <span style={{ fontSize: '0.7rem', color: 'rgba(255,255,255,0.4)' }}>香农特征熵 (复杂度)</span>
              <span style={{ fontSize: '0.9rem', fontFamily: 'monospace', color: '#10B981', fontWeight: 'bold' }}>
                {previewPoint.entropy}
              </span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column' }}>
              <span style={{ fontSize: '0.7rem', color: 'rgba(255,255,255,0.4)' }}>清晰度变差 (Laplacian)</span>
              <span style={{ fontSize: '0.9rem', fontFamily: 'monospace', color: '#FF8C00', fontWeight: 'bold' }}>
                {previewPoint.blurriness}
              </span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gridColumn: 'span 2' }}>
              <span style={{ fontSize: '0.7rem', color: 'rgba(255,255,255,0.4)' }}>大盘健康评估</span>
              <span style={{ fontSize: '0.85rem', color: stateColor, fontWeight: 'bold' }}>
                {statusText}
              </span>
            </div>
          </div>

          <div style={{
            display: 'flex',
            gap: '12px',
            marginTop: '5px'
          }}>
            <button
              onClick={() => handleRestore(previewPoint.id)}
              style={{
                flex: 1,
                padding: '10px',
                borderRadius: '8px',
                border: '1px solid #5eead4',
                background: 'rgba(94, 234, 212, 0.05)',
                color: '#5eead4',
                fontSize: '0.85rem',
                fontWeight: 'bold',
                cursor: 'pointer',
                boxShadow: 'var(--shadow-sm)',
                transition: 'all 0.2s'
              }}
            >
              🔄 找回并重刷
            </button>
            <button
              onClick={() => handleDelete(previewPoint.id)}
              style={{
                flex: 1,
                padding: '10px',
                borderRadius: '8px',
                border: '1px solid #ef4444',
                background: 'rgba(255, 62, 108, 0.05)',
                color: '#ef4444',
                fontSize: '0.85rem',
                fontWeight: 'bold',
                cursor: 'pointer',
                boxShadow: 'var(--shadow-sm)',
                transition: 'all 0.2s'
              }}
            >
              🔥 彻底物理粉碎
            </button>
          </div>
        </div>
      </div>
    );
  };

  const missingImages = integrityReport?.missing_images || [];
  const missingCount = integrityReport?.missing_count || 0;
  const totalImages = integrityReport?.total_images || 0;
  const hygieneCategories = (storageHygienePreview?.categories || []).filter((category) => category.count > 0);
  const hygieneReadOnly = storageHygienePreview?.read_only === true;
  useWorkflowTargetFocus('archive', `${integrityLoading}-${storageHygieneLoading}-${missingCount}`);

  return (
    <div className="archive-dashboard-container" style={{ display: 'flex', flexDirection: 'column', gap: '20px', padding: '10px 0' }}>

      {/* 赛博朋克全局底座健康监控 HUD */}
      <SystemHealthPanel showToast={showToast} />

      {/* 顶部标题与描述栏 */}
      <div className="glass-panel crawler-title-sec" style={{ position: 'relative', overflow: 'hidden' }}>
        <div style={{ position: 'absolute', top: 0, right: 0, bottom: 0, width: '30%', background: 'linear-gradient(90deg, transparent, rgba(94, 234, 212, 0.04))', pointerEvents: 'none' }} />
        <h2 style={{ margin: 0, fontSize: '1.25rem', display: 'flex', alignItems: 'center', gap: '10px', color: '#5eead4' }}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>
          </svg>
          数据资产一键清洗归档 Pipeline
        </h2>
        <p className="crawler-desc" style={{ margin: '8px 0 0 0', fontSize: '0.85rem', color: 'rgba(255,255,255,0.6)' }}>
          自动化串接【数据物理过期清理】→【BK-Tree 高维感知指纹去重】→【拉普拉斯模糊校验】→【香农熵复杂度评估】。保障训练准备数据包只包含最具独特性、最高清的优质数据资产。
        </p>
      </div>

      {/* 参数输入与启动模块 */}
      <div className="glass-panel" data-workflow-section="storage_integrity" style={{
        padding: '18px',
        border: missingCount > 0 ? '1px solid rgba(255, 140, 0, 0.35)' : '1px solid rgba(16, 185, 129, 0.28)',
        background: missingCount > 0 ? 'rgba(255, 140, 0, 0.035)' : 'rgba(16, 185, 129, 0.025)'
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', gap: '16px', alignItems: 'flex-start', flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', gap: '12px', alignItems: 'flex-start', minWidth: '260px', flex: 1 }}>
            <div style={{
              width: '38px',
              height: '38px',
              borderRadius: '8px',
              display: 'grid',
              placeItems: 'center',
              color: missingCount > 0 ? '#FF8C00' : '#10B981',
              background: missingCount > 0 ? 'rgba(255, 140, 0, 0.10)' : 'rgba(16, 185, 129, 0.10)',
              border: missingCount > 0 ? '1px solid rgba(255, 140, 0, 0.30)' : '1px solid rgba(16, 185, 129, 0.30)'
            }}>
              {missingCount > 0 ? <FileWarning size={20} /> : <ShieldCheck size={20} />}
            </div>
            <div>
              <h3 style={{ margin: 0, fontSize: '0.98rem', color: 'var(--text-primary)', letterSpacing: '0.4px' }}>
                存储完整性哨兵
              </h3>
              <p style={{ margin: '6px 0 0 0', color: 'var(--text-secondary)', fontSize: '0.78rem', lineHeight: 1.55 }}>
                扫描数据库中仍有记录、但磁盘文件已经不存在的图片资产。清理操作只删除数据库记录及其标注，不会触碰仍存在的物理文件。
              </p>
            </div>
          </div>

          <div style={{ display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' }}>
            <div style={{ textAlign: 'right', minWidth: '122px' }}>
              <div style={{ fontSize: '1.45rem', fontWeight: 800, color: missingCount > 0 ? '#FF8C00' : '#10B981', fontFamily: 'monospace', lineHeight: 1 }}>
                {integrityLoading ? '...' : missingCount}
              </div>
              <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)', marginTop: '4px' }}>
                缺失记录 / 总记录 {totalImages}
              </div>
            </div>
            <button
              type="button"
              onClick={loadStorageIntegrity}
              disabled={integrityLoading || integrityCleaning}
              className="btn-secondary"
              style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', height: '34px', padding: '0 12px' }}
              title="重新扫描缺失文件记录"
            >
              {integrityLoading ? <RefreshCw size={14} className="animate-spin" /> : <Search size={14} />}
              扫描
            </button>
            <button
              type="button"
              onClick={handleCleanupMissingRecords}
              disabled={missingCount <= 0 || integrityLoading || integrityCleaning}
              className="btn-primary"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                height: '34px',
                padding: '0 12px',
                opacity: missingCount <= 0 ? 0.55 : 1,
                cursor: missingCount <= 0 ? 'not-allowed' : 'pointer'
              }}
              title="清理缺失文件记录"
            >
              <Trash2 size={14} />
              {integrityCleaning ? '清理中' : '清理'}
            </button>
          </div>
        </div>

        {missingImages.length > 0 && (
          <div style={{ marginTop: '14px', display: 'grid', gap: '8px' }}>
            {missingImages.slice(0, 5).map((item) => (
              <div key={item.id} style={{
                display: 'grid',
                gridTemplateColumns: '72px minmax(0, 1fr)',
                gap: '10px',
                alignItems: 'center',
                padding: '8px 10px',
                borderRadius: '7px',
                background: 'rgba(0, 0, 0, 0.16)',
                border: '1px solid rgba(255, 255, 255, 0.06)'
              }}>
                <span style={{ fontSize: '0.72rem', color: '#FF8C00', fontFamily: 'monospace' }}>ID {item.id}</span>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: '0.76rem', color: 'var(--text-primary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {item.filename}
                  </div>
                  <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', marginTop: '2px' }}>
                    {item.local_path}
                  </div>
                </div>
              </div>
            ))}
            {integrityReport?.truncated && (
              <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', textAlign: 'right' }}>
                结果较多，仅显示前 {missingImages.length} 条。
              </div>
            )}
          </div>
        )}
      </div>

      <div className="glass-panel archive-storage-hygiene-preview" data-workflow-section="storage_hygiene">
        <div className="archive-storage-hygiene-header">
          <div>
            <h3 className="archive-storage-hygiene-title">存储卫生清理预览</h3>
            <p className="archive-storage-hygiene-desc">
              按当前清理策略只读扫描运行产物，帮助你在启动清洗归档 Pipeline 前确认候选冗余文件；预览不会删除、移动或隔离任何文件。
            </p>
          </div>
          <button
            type="button"
            onClick={loadStorageHygienePreview}
            disabled={storageHygieneLoading}
            className="btn-secondary archive-storage-hygiene-refresh"
          >
            <RefreshCw size={14} className={storageHygieneLoading ? 'animate-spin' : ''} />
            {storageHygieneLoading ? '扫描中' : '刷新预览'}
          </button>
        </div>

        <div className="archive-storage-hygiene-metrics">
          <div className="archive-storage-hygiene-metric">
            <span>候选冗余项</span>
            <strong>{storageHygieneLoading ? '...' : storageHygienePreview?.total_candidates ?? 0}</strong>
          </div>
          <div className="archive-storage-hygiene-metric">
            <span>预计占用空间</span>
            <strong>{storageHygieneLoading ? '...' : formatStorageBytes(storageHygienePreview?.total_bytes || 0)}</strong>
          </div>
          <div className="archive-storage-hygiene-metric">
            <span>执行模式</span>
            <strong className={hygieneReadOnly ? 'safe' : 'warning'}>
              {hygieneReadOnly ? '只读预览' : '状态未知'}
            </strong>
          </div>
        </div>

        {storageHygieneError && (
          <div className="archive-storage-hygiene-error">
            预览加载失败：{storageHygieneError}
          </div>
        )}

        {!storageHygieneError && hygieneCategories.length === 0 && !storageHygieneLoading && (
          <div className="archive-storage-hygiene-empty">
            当前未发现会被清理策略命中的运行产物。可以继续采集、处理、标注和训练准备流程。
          </div>
        )}

        {hygieneCategories.length > 0 && (
          <div className="archive-storage-hygiene-category-grid">
            {hygieneCategories.slice(0, 6).map((category) => (
              <div className="archive-storage-hygiene-category" key={category.key}>
                <div>
                  <strong>{category.title}</strong>
                  <span>{category.count} 项 · {formatStorageBytes(category.bytes)}</span>
                </div>
                {category.truncated && <em>仅显示部分样例</em>}
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="glass-panel" style={{ padding: '20px' }}>
        <h3 style={{ margin: '0 0 15px 0', fontSize: '0.95rem', color: '#cbd5e1', letterSpacing: '0.5px' }}>
          Pipeline 配置与触发器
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
              style={{
                width: '100%',
                padding: '10px',
                height: '38px',
                cursor: currentTaskId ? 'not-allowed' : 'pointer',
                background: currentTaskId ? 'rgba(255,255,255,0.05)' : 'var(--accent-color)',
                color: currentTaskId ? 'var(--text-muted)' : '#06221f',
                fontWeight: 800
              }}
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
              boxShadow: 'none',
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

            <div className="glass-panel hud-stats-card" style={{ padding: '15px', position: 'relative', borderLeft: '4px solid #5eead4' }}>
              <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.4)', letterSpacing: '0.5px' }}>TOTAL CHECKED</div>
              <div className="archive-stat-value" style={{ color: '#fff' }}>
                {reportData.stats.total_checked}
              </div>
              <div style={{ fontSize: '0.7rem', color: '#5eead4', marginTop: '5px' }}>
                已审计的媒体文件总量
              </div>
            </div>

            <div className="glass-panel hud-stats-card" style={{ padding: '15px', position: 'relative', borderLeft: '4px solid #ef4444' }}>
              <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.4)', letterSpacing: '0.5px' }}>DUPLICATES FOUND</div>
              <div className="archive-stat-value" style={{ color: '#ef4444' }}>
                {reportData.stats.duplicates_found}
              </div>
              <div style={{ fontSize: '0.7rem', color: 'rgba(255,255,255,0.4)', marginTop: '5px' }}>
                占 {reportData.stats.total_checked > 0 ? ((reportData.stats.duplicates_found / reportData.stats.total_checked) * 100).toFixed(1) : 0}% 的高维冗余资产
              </div>
            </div>

            <div className="glass-panel hud-stats-card" style={{ padding: '15px', position: 'relative', borderLeft: '4px solid #FF8C00' }}>
              <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.4)', letterSpacing: '0.5px' }}>LOW RESOLUTION (BLUR)</div>
              <div className="archive-stat-value" style={{ color: '#FF8C00' }}>
                {reportData.stats.blurry_found}
              </div>
              <div style={{ fontSize: '0.7rem', color: 'rgba(255,255,255,0.4)', marginTop: '5px' }}>
                低于清晰度阈值的模糊图像
              </div>
            </div>

            <div className="glass-panel hud-stats-card" style={{ padding: '15px', position: 'relative', borderLeft: '4px solid #10B981' }}>
              <div style={{ fontSize: '0.75rem', color: 'rgba(255,255,255,0.4)', letterSpacing: '0.5px' }}>EXPIRED CLEANED</div>
              <div className="archive-stat-value" style={{ color: '#10B981' }}>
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

      {previewPoint && renderPreviewModal()}
    </div>
  );
}
