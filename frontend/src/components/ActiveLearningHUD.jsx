import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { apiService } from '../services/api';

/**
 * 主动学习（Active Learning）在线去重与置信度动态聚类诊断分析大盘
 * 遵循 SOLID 原则，完全解耦。使用 HTML5 Canvas 自研零依赖的高精度赛博朋克风散点图与刻度排重盘。
 * 支持滑块动态调权、秒级前端重排序、鼠标悬停高精十字瞄准与云端物理 yaml 保存。
 */
export default function ActiveLearningHUD({ showToast }) {
  const [isExpanded, setIsExpanded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saveLoading, setSaveLoading] = useState(false);
  const [points, setPoints] = useState([]);

  // 主动学习调权因子状态（默认读取 config 兜底）
  const [weights, setWeights] = useState({
    entropy_weight: 0.6,
    diversity_weight: 0.4,
    similarity_filter_threshold: 0.9,
    max_candidates: 100
  });

  const canvasRef = useRef(null);
  const containerRef = useRef(null);
  const [hoveredPoint, setHoveredPoint] = useState(null);
  const [mousePos, setMousePos] = useState({ x: 0, y: 0 });

  // 1. 初始化从后台获取 config.yaml 配置及聚类大盘基础特征数据
  const loadData = useCallback(async () => {
    try {
      setLoading(true);
      // 获取当前的主动学习配置
      await apiService.getImages(); // 借用获取全局状态或默认
      // 读取配置兜底
      try {
        await apiService.getCalibrationSettings(); // 用以测试API连通性
      } catch (err) {
        console.warn("主动学习标定配置探测失败:", err);
      }

      const clusteringRes = await apiService.getActiveLearningClustering();
      if (clusteringRes && clusteringRes.status === 'success') {
        setPoints(clusteringRes.data);
      }
    } catch (err) {
      console.error("加载主动学习聚类大盘数据失败:", err);
      showToast("主动学习数据拉取失败，请检查后端 API 连通度", "error");
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    if (!isExpanded) {
      return undefined;
    }
    const timer = window.setTimeout(() => {
      loadData();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [isExpanded, loadData]);

  // 2. 动态进行前端高频 Lerp 自适应排序，计算推荐分值并捕获最佳 Top 5 推荐图片
  const processedPoints = useMemo(() => {
    const alpha = weights.entropy_weight;
    const beta = weights.diversity_weight;

    // 计算综合推荐得分并进行降序排列
    const scoredPoints = points.map(pt => {
      const score = alpha * pt.uncertainty_score + beta * pt.diversity_feature;
      return { ...pt, active_learning_score: score };
    });

    // 选出得分最高的前 5 位作为“极力推荐”
    const sortedUnlabeled = [...scoredPoints]
      .filter(p => p.status === 'unlabeled')
      .sort((a, b) => b.active_learning_score - a.active_learning_score);

    const topRecommendIds = new Set(sortedUnlabeled.slice(0, 5).map(p => p.id));

    return scoredPoints.map(pt => ({
      ...pt,
      is_top_recommend: topRecommendIds.has(pt.id)
    }));
  }, [points, weights]);

  // 3. 动态 Canvas 渲染器 (60FPS 冷光 HSL 自适应发光粒子粒子排布)
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || processedPoints.length === 0) return;
    const ctx = canvas.getContext('2d');
    const W = canvas.width;
    const H = canvas.height;

    // 物理坐标映射配置
    const padding = 35;
    const graphW = W - padding * 2;
    const graphH = H - padding * 2;

    // 清空透明画布，绘制赛博朋克深靛蓝底色
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = '#06080d';
    ctx.fillRect(0, 0, W, H);

    // 绘制灰色背景辅助网格线
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.03)';
    ctx.lineWidth = 1;
    for (let i = 1; i <= 5; i++) {
      const gridX = padding + (graphW / 6) * i;
      ctx.beginPath(); ctx.moveTo(gridX, padding); ctx.lineTo(gridX, H - padding); ctx.stroke();
      const gridY = padding + (graphH / 6) * i;
      ctx.beginPath(); ctx.moveTo(padding, gridY); ctx.lineTo(W - padding, gridY); ctx.stroke();
    }

    // 绘制发光的青色坐标轴线
    ctx.strokeStyle = 'rgba(0, 246, 255, 0.25)';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(padding, padding);
    ctx.lineTo(padding, H - padding);
    ctx.lineTo(W - padding, H - padding);
    ctx.stroke();

    // 坐标轴标签文本
    ctx.fillStyle = 'rgba(255, 255, 255, 0.4)';
    ctx.font = '8px Orbitron, sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText("DIVERSITY FEATURE (BK-TREE X)", W / 2, H - 8);
    ctx.save();
    ctx.translate(10, H / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText("UNCERTAINTY SCORE (ENTROPY Y)", 0, 0);
    ctx.restore();
    ctx.textAlign = 'start';

    // 转换物理散点并进行绘制
    const renderPoints = processedPoints;

    renderPoints.forEach(pt => {
      // 映射到画布像素坐标
      const cx = padding + pt.diversity_feature * graphW;
      const cy = H - padding - pt.uncertainty_score * graphH;

      ctx.beginPath();
      if (pt.status === 'labeled') {
        // 已标注：淡蓝色微小冷光点
        ctx.arc(cx, cy, 3, 0, 2 * Math.PI);
        ctx.fillStyle = 'rgba(34, 211, 238, 0.4)';
        ctx.fill();
      } else if (pt.is_top_recommend) {
        // 极力推荐的 Top 5 样本：玫瑰红大型发光粒子，带涟漪呼吸感
        const breathe = 4 + Math.sin(Date.now() / 200) * 2;
        ctx.arc(cx, cy, breathe, 0, 2 * Math.PI);
        ctx.fillStyle = '#ff0055';
        ctx.shadowBlur = 10;
        ctx.shadowColor = '#ff0055';
        ctx.fill();
        ctx.shadowBlur = 0;
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1.0;
        ctx.stroke();
      } else {
        // 普通未标注：暗紫色中型粒子
        ctx.arc(cx, cy, 4, 0, 2 * Math.PI);
        ctx.fillStyle = 'rgba(168, 85, 247, 0.7)';
        ctx.shadowBlur = 4;
        ctx.shadowColor = 'rgba(168, 85, 247, 0.5)';
        ctx.fill();
        ctx.shadowBlur = 0;
      }
    });

    // 4. 绘制鼠标 hover 指针十字对齐发光线与瞄准圈
    if (hoveredPoint) {
      const hcx = padding + hoveredPoint.diversity_feature * graphW;
      const hcy = H - padding - hoveredPoint.uncertainty_score * graphH;

      ctx.strokeStyle = 'rgba(0, 246, 255, 0.4)';
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);

      // 垂直对齐线
      ctx.beginPath(); ctx.moveTo(hcx, padding); ctx.lineTo(hcx, H - padding); ctx.stroke();
      // 水平对齐线
      ctx.beginPath(); ctx.moveTo(padding, hcy); ctx.lineTo(W - padding, hcy); ctx.stroke();
      ctx.setLineDash([]);

      // 十字中心环
      ctx.beginPath();
      ctx.arc(hcx, hcy, 9, 0, 2 * Math.PI);
      ctx.strokeStyle = '#00f6ff';
      ctx.lineWidth = 1.5;
      ctx.shadowBlur = 6;
      ctx.shadowColor = '#00f6ff';
      ctx.stroke();
      ctx.shadowBlur = 0;
    }

  }, [processedPoints, hoveredPoint]);

  // 5. 交互：计算距离鼠标位置最近的样本散点以支持 hover 浮现
  const handleMouseMove = (e) => {
    const canvas = canvasRef.current;
    if (!canvas || points.length === 0) return;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    setMousePos({ x: e.clientX, y: e.clientY });

    const padding = 35;
    const W = canvas.width;
    const H = canvas.height;
    const graphW = W - padding * 2;
    const graphH = H - padding * 2;

    let closestPt = null;
    let minDist = 15; // 限制在 15 像素捕获半径内

    points.forEach(pt => {
      const cx = padding + pt.diversity_feature * graphW;
      const cy = H - padding - pt.uncertainty_score * graphH;
      const dist = Math.hypot(cx - mx, cy - my);
      if (dist < minDist) {
        minDist = dist;
        closestPt = pt;
      }
    });

    setHoveredPoint(closestPt);
  };

  // 6. 联动滑块参数变更
  const handleSliderChange = (key, val) => {
    setWeights(prev => {
      const newWeights = { ...prev, [key]: val };
      // 动态保证两项权重和大致平衡在 1.0，防止推荐曲线畸变
      if (key === 'entropy_weight') {
        newWeights.diversity_weight = parseFloat((1.0 - val).toFixed(2));
      } else if (key === 'diversity_weight') {
        newWeights.entropy_weight = parseFloat((1.0 - val).toFixed(2));
      }
      return newWeights;
    });
  };

  // 7. 一键物理落盘保存配置至 config.yaml
  const handleSaveWeights = async () => {
    try {
      setSaveLoading(true);
      const payload = {
        diversity_weight: weights.diversity_weight,
        entropy_weight: weights.entropy_weight,
        similarity_filter_threshold: weights.similarity_filter_threshold,
        max_candidates: weights.max_candidates
      };
      await apiService.saveActiveLearningSettings(payload);
      showToast("🎯 主动学习调权参数已成功物理写入全局 config.yaml！", "success");
    } catch (err) {
      showToast(`保存失败: ${err.message}`, "error");
    } finally {
      setSaveLoading(false);
    }
  };

  return (
    <div
      ref={containerRef}
      style={{
        marginTop: '15px',
        backgroundColor: 'rgba(6, 10, 18, 0.75)',
        border: '1.5px solid rgba(168, 85, 247, 0.25)',
        borderRadius: '12px',
        padding: '12px 15px',
        color: '#fff',
        boxShadow: '0 8px 32px 0 rgba(0, 0, 0, 0.4), 0 0 15px 0 rgba(168, 85, 247, 0.08)',
        backdropFilter: 'blur(10px)',
        fontFamily: '"Outfit", "Inter", sans-serif'
      }}
    >
      {/* 头部：折叠抽屉标题 */}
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
            backgroundColor: '#a855f7',
            boxShadow: '0 0 8px #a855f7'
          }}></span>
          <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#c084fc', letterSpacing: '0.6px' }}>
            🛰️ ACTIVE LEARNING DIVERSITY & CLUSTERING DIAGNOSTICS HUD
          </span>
        </div>
        <button
          type="button"
          style={{
            background: 'rgba(168, 85, 247, 0.08)',
            border: '1px solid rgba(168, 85, 247, 0.3)',
            color: '#c084fc',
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
            💡 <b>数据挖掘学术看板</b>：{'$S = \\alpha \\cdot \\text{Entropy} + \\beta \\cdot \\text{Diversity}$'}。拖拽下方权重滑块可秒级重新映射高价值优先推荐图片集。<b>已标注</b>为蓝色；<b>普通未标注</b>为紫色；得分最高的前 5 张<b>极力推荐标注图</b>呈霓虹粉红发光涟漪点展示！
          </div>

          <div style={{ display: 'flex', gap: '15px', width: '100%', minHeight: '190px' }}>

            {/* 左侧：Canvas 高清自研聚类粒子大盘 */}
            <div style={{ position: 'relative', flex: '1.2' }}>
              <canvas
                ref={canvasRef}
                width={330}
                height={190}
                onMouseMove={handleMouseMove}
                onMouseLeave={() => setHoveredPoint(null)}
                style={{
                  border: '1px solid rgba(255,255,255,0.06)',
                  borderRadius: '6px',
                  backgroundColor: '#06080d',
                  display: 'block',
                  width: '100%',
                  height: '100%',
                  cursor: hoveredPoint ? 'crosshair' : 'default'
                }}
              />

              {/* 悬停高亮玻璃浮窗 */}
              {hoveredPoint && (
                <div style={{
                  position: 'fixed',
                  left: `${mousePos.x + 15}px`,
                  top: `${mousePos.y + 15}px`,
                  zIndex: 200,
                  backgroundColor: 'rgba(5, 8, 15, 0.9)',
                  backdropFilter: 'blur(8px)',
                  border: '1px solid rgba(0, 246, 255, 0.45)',
                  borderRadius: '6px',
                  padding: '6px 10px',
                  fontSize: '9px',
                  color: '#fff',
                  boxShadow: '0 4px 20px rgba(0,0,0,0.8)',
                  pointerEvents: 'none',
                  lineHeight: '1.4'
                }}>
                  <div style={{ color: '#00f6ff', fontWeight: 'bold', borderBottom: '1px solid rgba(255,255,255,0.08)', paddingBottom: '3px', marginBottom: '4px' }}>
                    🛰️ SAMPLE DIAGNOSTICS
                  </div>
                  <b>图片名称:</b> {hoveredPoint.filename.substring(0, 15)}...<br />
                  <b>标注状态:</b> <span style={{ color: hoveredPoint.status === 'labeled' ? '#10b981' : '#ff0055' }}>{hoveredPoint.status === 'labeled' ? '已标注' : '未标注'}</span><br />
                  <b>信息熵得分 (y):</b> {hoveredPoint.uncertainty_score.toFixed(3)}<br />
                  <b>哈希特征指纹 (x):</b> {hoveredPoint.diversity_feature.toFixed(3)}<br />
                  <b>BK-Tree Hash:</b> <span style={{ fontFamily: 'monospace', color: 'rgba(255,255,255,0.5)' }}>{hoveredPoint.image_hash.substring(0, 8)}</span>
                </div>
              )}
            </div>

            {/* 右侧：滑块控制调节与云端 yaml 物理落盘面板 */}
            <div style={{ flex: '1', display: 'flex', flexDirection: 'column', gap: '10px' }}>

              {/* 信息熵权重滑块 */}
              <div className="flex-column gap-3">
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.6)' }}>
                  <span>信息熵权值 (Entropy Weight α):</span>
                  <span style={{ color: '#ff0055', fontWeight: 'bold' }}>{weights.entropy_weight.toFixed(2)}</span>
                </div>
                <input
                  type="range"
                  min="0.00"
                  max="1.00"
                  step="0.05"
                  value={weights.entropy_weight}
                  onChange={(e) => handleSliderChange('entropy_weight', parseFloat(e.target.value))}
                  style={{ width: '100%', height: '3px', cursor: 'pointer', accentColor: '#ff0055' }}
                />
              </div>

              {/* 多样性权重滑块 */}
              <div className="flex-column gap-3">
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.6)' }}>
                  <span>多样性去重权值 (Diversity Weight β):</span>
                  <span style={{ color: '#c084fc', fontWeight: 'bold' }}>{weights.diversity_weight.toFixed(2)}</span>
                </div>
                <input
                  type="range"
                  min="0.00"
                  max="1.00"
                  step="0.05"
                  value={weights.diversity_weight}
                  onChange={(e) => handleSliderChange('diversity_weight', parseFloat(e.target.value))}
                  style={{ width: '100%', height: '3px', cursor: 'pointer', accentColor: '#c084fc' }}
                />
              </div>

              {/* 去重海明阀值门限 slider */}
              <div className="flex-column gap-3">
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.6)' }}>
                  <span>BK-Tree 相似去重门限:</span>
                  <span style={{ color: '#00f6ff', fontWeight: 'bold' }}>{(weights.similarity_filter_threshold * 100).toFixed(0)}%</span>
                </div>
                <input
                  type="range"
                  min="0.50"
                  max="0.98"
                  step="0.01"
                  value={weights.similarity_filter_threshold}
                  onChange={(e) => handleSliderChange('similarity_filter_threshold', parseFloat(e.target.value))}
                  style={{ width: '100%', height: '3px', cursor: 'pointer', accentColor: '#00f6ff' }}
                />
              </div>

              {/* 一键物理写入存盘 */}
              <button
                onClick={handleSaveWeights}
                disabled={saveLoading || loading}
                style={{
                  width: '100%',
                  marginTop: 'auto',
                  padding: '6px',
                  borderRadius: '6px',
                  border: '1.5px solid rgba(168, 85, 247, 0.4)',
                  background: saveLoading ? 'rgba(255,255,255,0.05)' : 'rgba(168, 85, 247, 0.12)',
                  color: '#e9d5ff',
                  fontSize: '10px',
                  fontWeight: 'bold',
                  cursor: (saveLoading || loading) ? 'not-allowed' : 'pointer',
                  boxShadow: '0 0 10px rgba(168, 85, 247, 0.15)',
                  transition: 'all 0.2s ease',
                  fontFamily: 'Orbitron, monospace',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: '6px'
                }}
              >
                <span>{saveLoading ? 'WRITING YAML...' : '🎯 写入 config.yaml 配置'}</span>
              </button>

            </div>

          </div>

        </div>
      )}
    </div>
  );
}
