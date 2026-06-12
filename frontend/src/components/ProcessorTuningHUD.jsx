import { useState, useEffect, useRef } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import { apiService } from '../services/api';

export default function ProcessorTuningHUD({
  showToast,
  onFilterChange, // 滤镜变化时通知上层画板重绘并传递当前激活的滤镜参数
  activeFilter,  // 上层托管的当前激活滤镜：'raw' | 'dehaze' | 'histogram' | 'binarization'
  setActiveFilter,
  useCloudOpenCV = false
}) {
  const containerRef = useRef(null);

  // 状态：图像算法核心参数
  const [params, setParams] = useState({
    binarization_threshold: 127,
    dehazing_omega: 0.95,
    dehazing_tmin: 0.1
  });

  const [loading, setLoading] = useState(false);
  const [isExpanded, setIsExpanded] = useState(false);
  const [theme, setTheme] = useState('dark');

  // 主题监听，完美自适应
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

  // 挂载时从全局 config.yaml 加载当前的物理参数
  useEffect(() => {
    const loadSettings = async () => {
      try {
        const data = await apiService.getProcessorSettings();
        if (data) {
          setParams(data);
        }
      } catch (err) {
        console.error('加载图像处理算子默认配置失败:', err);
      }
    };
    loadSettings();
  }, []);

  // 动画控制：算子调节面板的高低伸缩
  useGSAP(() => {
    if (isExpanded) {
      gsap.fromTo('.tuning-panel-body',
        { height: 0, opacity: 0, overflow: 'hidden' },
        { height: 'auto', opacity: 1, duration: 0.35, ease: 'power2.out' }
      );
    }
  }, { dependencies: [isExpanded], scope: containerRef });

  // 算子滑块参数变更
  const handleSliderChange = (key, val) => {
    const updatedParams = { ...params, [key]: val };
    setParams(updatedParams);

    // 触发回调，让上层 LabelerCanvas 能够即时重绘，达到毫秒级交互预览
    if (onFilterChange) {
      onFilterChange(activeFilter, updatedParams);
    }
  };

  // 滤镜模式发生切换
  const handleFilterModeChange = (mode) => {
    setActiveFilter(mode);
    if (onFilterChange) {
      onFilterChange(mode, params);
    }
    showToast(`在轨算子变更为：${
      mode === 'raw' ? '原始图' :
      mode === 'dehaze' ? '去雾增强' :
      mode === 'histogram' ? '直方图均衡' : '黑白二值化'
    }`, 'info');
  };

  // 一键同步到 config.yaml，应用至全局
  const handleSaveToGlobal = async () => {
    setLoading(true);
    try {
      await apiService.saveProcessorSettings(params);
      showToast('🎉 图像滤镜参数已成功写入全局 config.yaml 对应算子字段中！', 'success');
    } catch (err) {
      showToast(`物理保存失败: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  };

  const isDark = theme === 'dark';
  const colorAccent = isDark ? 'var(--accent-color)' : '#0891b2';
  const colorText = isDark ? 'rgba(255, 255, 255, 0.7)' : 'rgba(15, 23, 42, 0.8)';
  const colorTitle = isDark ? '#fff' : '#0f172a';
  const colorPanelBg = isDark ? 'rgba(11, 15, 23, 0.95)' : 'rgba(255, 255, 255, 0.96)';
  const colorBorder = isDark ? 'rgba(255, 255, 255, 0.08)' : 'rgba(0, 0, 0, 0.08)';

  return (
    <div
      ref={containerRef}
      className="processor-tuning-hud-container"
      style={{
        width: '100%',
        marginTop: '10px',
        background: isDark ? 'rgba(255, 255, 255, 0.02)' : 'rgba(0, 0, 0, 0.02)',
        border: `1px solid ${isDark ? 'rgba(255, 255, 255, 0.06)' : 'rgba(0, 0, 0, 0.06)'}`,
        borderRadius: '8px',
        padding: '10px 12px',
        fontFamily: '"Outfit", "Inter", sans-serif',
        transition: 'all 0.3s cubic-bezier(0.4, 0, 0.2, 1)'
      }}
    >
      {/* 头部：折叠开关 */}
      <div
        onClick={() => setIsExpanded(!isExpanded)}
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          cursor: 'pointer',
          userSelect: 'none'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke={colorAccent} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" style={{ filter: 'drop-shadow(0 0 4px var(--accent-color))' }}>
            <line x1="4" y1="21" x2="4" y2="14" />
            <line x1="4" y1="10" x2="4" y2="3" />
            <line x1="12" y1="21" x2="12" y2="12" />
            <line x1="12" y1="8" x2="12" y2="3" />
            <line x1="20" y1="21" x2="20" y2="16" />
            <line x1="20" y1="12" x2="20" y2="3" />
            <line x1="1" y1="14" x2="7" y2="14" />
            <line x1="9" y1="8" x2="15" y2="8" />
            <line x1="17" y1="16" x2="23" y2="16" />
          </svg>
          <span style={{ fontSize: '11px', fontWeight: 'bold', color: colorTitle, letterSpacing: '0.5px' }}>
            图像滤镜在轨微调
          </span>
        </div>
        <span style={{
          fontSize: '9px',
          color: colorAccent,
          fontWeight: 700,
          background: isDark ? 'rgba(0, 246, 255, 0.1)' : 'rgba(8, 145, 178, 0.1)',
          padding: '2px 8px',
          borderRadius: '20px',
          letterSpacing: '0.5px',
          display: 'flex',
          alignItems: 'center',
          gap: '4px',
          transition: 'all 0.2s ease'
        }}>
          {isExpanded ? '收起' : '展开'}
          <span style={{ transform: isExpanded ? 'rotate(180deg)' : 'rotate(0deg)', display: 'inline-block', transition: 'transform 0.2s ease' }}>
            ↓
          </span>
        </span>
      </div>

      {/* 面板内容体 */}
      {isExpanded && (
        <div className="tuning-panel-body" style={{ marginTop: '10px', borderTop: `1px solid ${colorBorder}`, paddingTop: '10px' }}>

          {/* OpenCV 真实滤波直通渲染开关 */}
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px', background: isDark ? 'rgba(34, 211, 238, 0.05)' : 'rgba(8, 145, 178, 0.05)', padding: '6px 8px', borderRadius: '6px', border: `1px solid ${isDark ? 'rgba(34, 211, 238, 0.2)' : 'rgba(8, 145, 178, 0.2)'}` }}>
            <span style={{ fontSize: '10px', color: colorText, fontWeight: 'bold' }}>⚡ OpenCV 云端真实滤波</span>
            <label className="switch-container" style={{ display: 'flex', alignItems: 'center', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={useCloudOpenCV}
                onChange={(e) => {
                  if (onFilterChange) {
                    onFilterChange(activeFilter, params, e.target.checked);
                  }
                  showToast(e.target.checked ? "⚡ 已开启云端 OpenCV 物理级真实去雾与直方均衡算子链！" : "💻 已回退为前端 GPU 模拟滤镜预览", "success");
                }}
                style={{ cursor: 'pointer' }}
              />
            </label>
          </div>

          {/* 在轨衍生算子选择 */}
          <div className="flex-column gap-6" style={{ marginBottom: '14px' }}>
            <span style={{ fontSize: '10px', color: colorText, fontWeight: 'bold' }}>在轨衍生滤镜预览</span>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '6px' }}>
              <button
                type="button"
                onClick={() => handleFilterModeChange('raw')}
                className={`tab-select-btn ${activeFilter === 'raw' ? 'active' : ''}`}
                style={{ padding: '0 8px', fontSize: '10px', height: '24px', justifyContent: 'center' }}
              >
                原始图像
              </button>
              <button
                type="button"
                onClick={() => handleFilterModeChange('dehaze')}
                className={`tab-select-btn ${activeFilter === 'dehaze' ? 'active' : ''}`}
                style={{ padding: '0 8px', fontSize: '10px', height: '24px', justifyContent: 'center' }}
              >
                路况去雾
              </button>
              <button
                type="button"
                onClick={() => handleFilterModeChange('histogram')}
                className={`tab-select-btn ${activeFilter === 'histogram' ? 'active' : ''}`}
                style={{ padding: '0 8px', fontSize: '10px', height: '24px', justifyContent: 'center' }}
              >
                直方匹配
              </button>
              <button
                type="button"
                onClick={() => handleFilterModeChange('binarization')}
                className={`tab-select-btn ${activeFilter === 'binarization' ? 'active' : ''}`}
                style={{ padding: '0 8px', fontSize: '10px', height: '24px', justifyContent: 'center' }}
              >
                黑白二值
              </button>
            </div>
          </div>

          {/* 联动算子滑块 */}
          {activeFilter !== 'raw' && (
            <div className="flex-column gap-12" style={{ marginBottom: '14px', padding: '10px', background: isDark ? 'rgba(255,255,255,0.01)' : 'rgba(0,0,0,0.02)', borderRadius: '6px', border: `1px solid ${colorBorder}` }}>

              {/* 1. 去雾算子 omega 参数 */}
              {activeFilter === 'dehaze' && (
                <div className="flex-column gap-6">
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '10px', color: colorText }}>
                    <span>去雾透视因子 (dehazing_omega):</span>
                    <span style={{ color: colorAccent, fontWeight: 'bold' }}>{params.dehazing_omega.toFixed(2)}</span>
                  </div>
                  <input
                    type="range"
                    min="0.50"
                    max="1.00"
                    step="0.01"
                    value={params.dehazing_omega}
                    onChange={(e) => handleSliderChange('dehazing_omega', parseFloat(e.target.value))}
                    className="cyber-range-slider"
                  />
                  <span style={{ fontSize: '8px', color: 'rgba(255,255,255,0.3)', marginTop: '2px' }}>
                    调节暗Dark通道去雾融合比重，数值越大去雾深度越强。
                  </span>
                </div>
              )}

              {/* 2. 去雾算子 tmin 参数 */}
              {activeFilter === 'dehaze' && (
                <div className="flex-column gap-6" style={{ marginTop: '6px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '10px', color: colorText }}>
                    <span>极低透射修正 (dehazing_tmin):</span>
                    <span style={{ color: colorAccent, fontWeight: 'bold' }}>{params.dehazing_tmin.toFixed(2)}</span>
                  </div>
                  <input
                    type="range"
                    min="0.01"
                    max="0.30"
                    step="0.01"
                    value={params.dehazing_tmin}
                    onChange={(e) => handleSliderChange('dehazing_tmin', parseFloat(e.target.value))}
                    className="cyber-range-slider"
                  />
                  <span style={{ fontSize: '8px', color: 'rgba(255,255,255,0.3)', marginTop: '2px' }}>
                    防止在深度去雾区域出现黑噪声及过度拟合修正。
                  </span>
                </div>
              )}

              {/* 3. 直方图匹配强度 */}
              {activeFilter === 'histogram' && (
                <div className="flex-column gap-6">
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '10px', color: colorText }}>
                    <span>暗光对比度修正比重:</span>
                    <span style={{ color: colorAccent, fontWeight: 'bold' }}>{(params.dehazing_omega * 100).toFixed(0)}%</span>
                  </div>
                  <input
                    type="range"
                    min="0.30"
                    max="1.00"
                    step="0.01"
                    value={params.dehazing_omega}
                    onChange={(e) => handleSliderChange('dehazing_omega', parseFloat(e.target.value))}
                    className="cyber-range-slider"
                  />
                  <span style={{ fontSize: '8px', color: 'rgba(255,255,255,0.3)', marginTop: '2px' }}>
                    基于 benchmark 参考图调整直方图对比度与伽马拉伸比重。
                  </span>
                </div>
              )}

              {/* 4. 二值化 Threshold */}
              {activeFilter === 'binarization' && (
                <div className="flex-column gap-6">
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '10px', color: colorText }}>
                    <span>二值分割阈值 (binarization_threshold):</span>
                    <span style={{ color: colorAccent, fontWeight: 'bold' }}>{params.binarization_threshold}</span>
                  </div>
                  <input
                    type="range"
                    min="10"
                    max="240"
                    step="1"
                    value={params.binarization_threshold}
                    onChange={(e) => handleSliderChange('binarization_threshold', parseInt(e.target.value))}
                    className="cyber-range-slider"
                  />
                  <span style={{ fontSize: '8px', color: 'rgba(255,255,255,0.3)', marginTop: '2px' }}>
                    像素灰度分界门限，低于阈值化为纯黑，高于阈值化为纯白。
                  </span>
                </div>
              )}

            </div>
          )}

          {/* 全局同步按钮 */}
          <button
            type="button"
            className="btn-premium-action"
            style={{ width: '100%', height: '28px', fontSize: '11px', justifyContent: 'center' }}
            disabled={loading}
            onClick={handleSaveToGlobal}
          >
            <span>{loading ? '保存中...' : '💾 应用为物理全局默认值'}</span>
          </button>
        </div>
      )}

    </div>
  );
}
