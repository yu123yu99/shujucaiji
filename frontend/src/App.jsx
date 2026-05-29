import React, { useState, useEffect, useRef } from 'react';
import CrawlerTab from './components/CrawlerTab';
import ProcessorTab from './components/ProcessorTab';
import LabelerTab from './components/LabelerTab';
import ModelTab from './components/ModelTab';
import ArchiveDashboard from './components/ArchiveDashboard';
import { apiService } from './services/api';
import { CustomToast, CustomDialog } from './components/CustomModal';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import './App.css';

export default function App() {
  const [activeTab, setActiveTab] = useState('crawler');
  const [selectedImage, setSelectedImage] = useState(null);
  const [selectedVideo, setSelectedVideo] = useState(null);
  const [images, setImages] = useState([]);
  const [refreshTrigger, setRefreshTrigger] = useState(0);
  
  // 主题状态：dark, light
  const [theme, setTheme] = useState('dark');

  const lockedImages = images.filter(img => img.locked_by);

  // 全局 Toast 和 Dialog 状态
  const [toast, setToast] = useState(null);
  const [dialog, setDialog] = useState(null);
  
  // 高性能简约模式状态
  const [performanceMode, setPerformanceMode] = useState(false);

  const containerRef = useRef(null);

  useEffect(() => {
    document.body.setAttribute('data-theme', 'dark');
  }, []);

  useEffect(() => {
    if (performanceMode) {
      document.body.setAttribute('data-performance', 'true');
    } else {
      document.body.removeAttribute('data-performance');
    }
  }, [performanceMode]);

  const toggleTheme = () => {
    const nextTheme = theme === 'dark' ? 'light' : 'dark';
    setTheme(nextTheme);
    document.body.setAttribute('data-theme', nextTheme);
    
    const isDark = nextTheme === 'dark';
    
    // 如果高性能模式已开启，为了避免数千个 DOM 元素重排，直接跳过 GSAP 长补间动画
    if (performanceMode) {
      return;
    }
    
    // 利用 GSAP 对全局主体颜色、边框、阴影进行 0.4s 的无缝柔和过渡
    gsap.to('body', {
      backgroundColor: isDark ? '#030508' : '#f0f2f6',
      color: isDark ? '#f8fafc' : '#0f172a',
      duration: 0.4,
      ease: 'power2.out'
    });
    
    gsap.to('.glass-panel, .double-bezel-outer, .double-bezel-inner, .input-field, select, textarea, .pipeline-item, .model-asset-card, .tab-select-container, .crawler-title-sec, .crawler-desc', {
      backgroundColor: isDark ? 'rgba(10, 14, 23, 0.65)' : 'rgba(255, 255, 255, 0.75)',
      borderColor: isDark ? 'rgba(255, 255, 255, 0.08)' : 'rgba(0, 0, 0, 0.08)',
      color: isDark ? '#cbd5e1' : '#334155',
      duration: 0.4,
      ease: 'power2.out'
    });
  };

  // 首次载入的 Reveal stagger 动效
  useGSAP(() => {
    const tl = gsap.timeline({ defaults: { ease: "power3.out" } });
    tl.from(".app-header", { y: -30, opacity: 0, duration: 0.8 })
      .from(".header-brand", { x: -20, opacity: 0, duration: 0.6 }, "-=0.4");
  }, { scope: containerRef });

  // 切换 Tab 时的主视口淡入滑入过渡
  useGSAP(() => {
    gsap.fromTo(".app-main", 
      { opacity: 0, y: 15 },
      { opacity: 1, y: 0, duration: 0.45, ease: "power2.out" }
    );
  }, { dependencies: [activeTab], scope: containerRef });

  const showToast = (message, type = 'info') => {
    setToast({ message, type });
  };

  const showAlert = (title, message, onConfirm) => {
    setDialog({
      type: 'alert',
      title,
      message,
      onConfirm: () => {
        setDialog(null);
        if (onConfirm) onConfirm();
      }
    });
  };

  const showConfirm = (title, message, onConfirm, onCancel) => {
    setDialog({
      type: 'confirm',
      title,
      message,
      onConfirm: () => {
        setDialog(null);
        if (onConfirm) onConfirm();
      },
      onCancel: () => {
        setDialog(null);
        if (onCancel) onCancel();
      }
    });
  };

  const showPrompt = (title, message, defaultValue, onConfirm, onCancel) => {
    setDialog({
      type: 'prompt',
      title,
      message,
      defaultValue,
      onConfirm: (val) => {
        setDialog(null);
        if (onConfirm) onConfirm(val);
      },
      onCancel: () => {
        setDialog(null);
        if (onCancel) onCancel();
      }
    });
  };

  const loadImagesList = async () => {
    try {
      const data = await apiService.getImages();
      setImages(data);
    } catch (err) {
      console.error("全局加载图片列表失败:", err);
      showToast("无法建立与平台的数据库通信连接", "error");
    }
  };

  useEffect(() => {
    loadImagesList();
    const timer = setInterval(loadImagesList, 5000);
    return () => clearInterval(timer);
  }, [refreshTrigger]);

  const triggerImageRefresh = () => {
    setRefreshTrigger(prev => prev + 1);
  };

  const handleImageSelected = (image) => {
    setSelectedImage(image);
    setActiveTab('labeler');
    showToast(`当前选定图像: ${image.filename}，进入标定流水线`, "info");
  };

  const handleVideoSelected = (video) => {
    setSelectedVideo(video);
    setActiveTab('processor');
    showToast(`当前选定多媒体: ${video.filename}，已挂载视频算子`, "info");
  };

  const handleImageProcessed = () => {
    triggerImageRefresh();
  };

  const handleLabelSaved = () => {
    triggerImageRefresh();
    if (selectedImage) {
      setSelectedImage({
        ...selectedImage,
        status: 'labeled'
      });
    }
  };

  return (
    <div ref={containerRef} className="layout-container">
      
      {/* 顶部悬浮清冷 Header */}
      <header className="glass-panel app-header">
        {/* 品牌名称与清冷语境 */}
        <div className="header-brand">
          <div className="header-logo-container">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--accent-color)" strokeWidth="2">
              <path d="M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5"/>
            </svg>
          </div>
          <div>
            <h1 className="header-title">
              COLLECTIVE.AI
            </h1>
            <span className="header-subtitle">
              Continuous dataset curation and training pipeline.
            </span>
          </div>
        </div>

        {/* Tab 导航标签 - Emerald Style */}
        <nav className="header-nav">
          {[
            { id: 'crawler', label: '即时采集', icon: 'M21 12a9 9 0 0 1-9 9m9-9a9 9 0 0 0-9-9m9 9H3m9 9a9 9 0 0 1-9-9m9 9c1.657 0 3-4.03 3-9s-1.343-9-3-9m0 18c-1.657 0-3-4.03-3-9s1.343-9 3-9' },
            { id: 'processor', label: '预处理算子', icon: 'M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z' },
            { id: 'labeler', label: '智能标定', icon: 'M12 20h9M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z' },
            { id: 'archive', label: '归档清洗', icon: 'M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z' },
            { id: 'model', label: '反哺微调', icon: 'M22 12h-4l-3 9L9 3l-3 9H2' }
          ].map(tab => {
            const isSelected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`${isSelected ? 'btn-primary' : 'btn-secondary'} header-nav-btn`}
              >
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" className="header-nav-btn-icon">
                  <path d={tab.icon}/>
                </svg>
                {tab.label}
              </button>
            );
          })}
        </nav>

        {/* 高性能模式 Toggle 按钮 */}
        <button
          type="button"
          onClick={() => setPerformanceMode(prev => !prev)}
          className={`perf-toggle-btn ${performanceMode ? 'active' : ''}`}
          title={performanceMode ? '关闭高性能简约模式（恢复极致赛博视觉细节）' : '开启高性能简约模式（关闭高开销视觉动画以获得极致流畅）'}
        >
          {/* 闪电图标 */}
          <svg width="16" height="16" viewBox="0 0 24 24" fill={performanceMode ? "var(--accent-color)" : "none"} stroke="var(--accent-color)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
            <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>
          </svg>
        </button>

        {/* 深浅色主题切换按钮 */}
        <button
          type="button"
          onClick={toggleTheme}
          className="theme-toggle-btn"
          title={theme === 'dark' ? '切换至浅色保护模式' : '切换至赛博深色模式'}
        >
          {theme === 'dark' ? (
            /* 太阳图标 */
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--accent-color)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="5"/>
              <line x1="12" y1="1" x2="12" y2="3"/>
              <line x1="12" y1="21" x2="12" y2="23"/>
              <line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/>
              <line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/>
              <line x1="1" y1="12" x2="3" y2="12"/>
              <line x1="21" y1="12" x2="23" y2="12"/>
              <line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/>
              <line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/>
            </svg>
          ) : (
            /* 月亮图标 */
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--accent-color)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>
            </svg>
          )}
        </button>
      </header>

      {/* 多人在线协作大盘 HUD 状态条 */}
      <div className="collaboration-hud glass-panel">
        <div className="collaboration-hud-left">
          <span className={`collaboration-hud-dot ${lockedImages.length > 0 ? 'active' : ''}`} />
          <span className="collaboration-hud-text">
            {lockedImages.length === 0 
              ? "🟢 协作大盘：当前系统无独占冲突，全量样本可编辑" 
              : `🔒 协作大盘：当前有 ${lockedImages.length} 个样本被独占编辑中`}
          </span>
        </div>
        {lockedImages.length > 0 && (
          <div className="collaboration-hud-list">
            {lockedImages.map(img => (
              <div key={img.id} className="collaboration-hud-item" title={`锁定人: ${img.locked_by}，锁定时间: ${img.locked_at}`} onClick={() => handleImageSelected(img)}>
                <img src={`/api/images/${img.id}/binary`} alt="" className="collaboration-hud-thumb" />
                <span className="collaboration-hud-user">{img.locked_by}</span>
                <span className="collaboration-hud-lock-icon">🔒</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 主体视口区域 */}
      <main className="app-main">
        {activeTab === 'crawler' && (
          <CrawlerTab 
            images={images}
            onImagesLoaded={setImages}
            onImageSelected={handleImageSelected} 
            refreshImagesTrigger={refreshTrigger}
            onVideoSelected={handleVideoSelected}
            showToast={showToast}
            showAlert={showAlert}
            showConfirm={showConfirm}
          />
        )}
        {activeTab === 'processor' && (
          <ProcessorTab 
            selectedImage={selectedImage} 
            onImageProcessed={handleImageProcessed}
            selectedVideo={selectedVideo}
            setSelectedVideo={setSelectedVideo}
            showToast={showToast}
            showAlert={showAlert}
            showConfirm={showConfirm}
          />
        )}
        {activeTab === 'labeler' && (
          <LabelerTab 
            selectedImage={selectedImage} 
            images={images}
            onNavigateImage={setSelectedImage}
            onLabelSaved={handleLabelSaved}
            showToast={showToast}
            showAlert={showAlert}
            showConfirm={showConfirm}
            showPrompt={showPrompt}
          />
        )}
        {activeTab === 'archive' && (
          <ArchiveDashboard 
            showToast={showToast}
            showAlert={showAlert}
            showConfirm={showConfirm}
          />
        )}
        {activeTab === 'model' && (
          <ModelTab 
            showToast={showToast}
            showAlert={showAlert}
            showConfirm={showConfirm}
          />
        )}
      </main>

      {/* 全局自定义模态渲染器 */}
      <CustomToast toast={toast} onClose={() => setToast(null)} />
      <CustomDialog dialog={dialog} />

      {/* 赛博噪点生成器，用于 CSS filter: url(#cyber-noise) 滤镜质感 */}
      <svg style={{ position: 'absolute', width: 0, height: 0, pointerEvents: 'none' }}>
        <filter id="cyber-noise">
          <feTurbulence type="fractalNoise" baseFrequency="0.8" numOctaves="3" stitchTiles="stitch" />
          <feColorMatrix type="matrix" values="0 0 0 0 0   0 0 0 0 0   0 0 0 0 0  0 0 0 0.04 0" />
          <feComposite operator="in" in2="SourceGraphic" />
          <feBlend mode="overlay" in2="SourceGraphic" />
        </filter>
      </svg>
      
    </div>
  );
}
