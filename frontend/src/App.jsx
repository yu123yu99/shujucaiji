import { useState, useEffect, useRef, useCallback, Suspense, lazy } from 'react';
import {
  Archive,
  BrainCircuit,
  Gauge,
  Globe2,
  HeartPulse,
  Layers3,
  Moon,
  PenTool,
  Sun,
  WandSparkles,
  Zap
} from 'lucide-react';
import CollaborationHUD from './components/CollaborationHUD';
import DashboardTab from './components/DashboardTab';
import { useWebSocket } from './hooks/useWebSocket';
import { apiService } from './services/api';
import { useStatus } from './context/StatusContext';
import { getAsyncServiceNotice } from './utils/systemStatus';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import './App.css';
import './theme/LightThemeOverrides.css';
import './theme/PerformanceMode.css';

const CrawlerTab = lazy(() => import('./components/CrawlerTab'));
const ProcessorTab = lazy(() => import('./components/ProcessorTab'));
const LabelerTab = lazy(() => import('./components/LabelerTab'));
const ModelTab = lazy(() => import('./components/ModelTab'));
const ArchiveDashboard = lazy(() => import('./components/ArchiveDashboard'));
const ActiveLearningDashboard = lazy(() => import('./components/ActiveLearningDashboard'));
const SystemHealthPanel = lazy(() => import('./components/SystemHealthPanel'));

const NAV_TABS = [
  { id: 'dashboard', label: '全局大盘', Icon: Gauge },
  { id: 'crawler', label: '即时采集', Icon: Globe2 },
  { id: 'processor', label: '预处理算子', Icon: WandSparkles },
  { id: 'labeler', label: '智能标定', Icon: PenTool },
  { id: 'activeLearning', label: '主动学习', Icon: BrainCircuit },
  { id: 'archive', label: '归档清洗', Icon: Archive },
  { id: 'model', label: '训练准备', Icon: Layers3 }
];

export default function App() {
  const [activeTab, setActiveTab] = useState('dashboard');
  const [selectedImage, setSelectedImage] = useState(null);
  const [selectedVideo, setSelectedVideo] = useState(null);
  const [images, setImages] = useState([]);
  const [refreshTrigger, setRefreshTrigger] = useState(0);
  const [theme, setTheme] = useState('dark');
  const [asyncServiceNotice, setAsyncServiceNotice] = useState(null);
  const [performanceMode, setPerformanceMode] = useState(false);
  const [showHealthPanel, setShowHealthPanel] = useState(false);

  const { showToast, showAlert, showConfirm, showPrompt } = useStatus();
  const containerRef = useRef(null);

  useEffect(() => {
    document.body.setAttribute('data-theme', 'dark');
  }, []);

  const checkConnectivity = async () => {
    try {
      const status = await apiService.getSystemStatus();
      setAsyncServiceNotice(getAsyncServiceNotice(status));
    } catch (err) {
      console.error('检查系统连通性失败', err);
    }
  };

  useEffect(() => {
    checkConnectivity();
    const interval = setInterval(checkConnectivity, 15000);
    return () => clearInterval(interval);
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
  };

  useGSAP(() => {
    const tl = gsap.timeline({ defaults: { ease: 'power3.out' } });
    tl.from('.app-header', { y: -30, opacity: 0, duration: 0.8 })
      .from('.header-brand', { x: -20, opacity: 0, duration: 0.6 }, '-=0.4');
  }, { scope: containerRef });

  useGSAP(() => {
    gsap.fromTo(
      '.app-main',
      { opacity: 0, y: 15 },
      { opacity: 1, y: 0, duration: 0.45, ease: 'power2.out' }
    );
  }, { dependencies: [activeTab], scope: containerRef });

  const loadImagesList = useCallback(async () => {
    try {
      const data = await apiService.getImages();
      setImages(data);
    } catch (err) {
      console.error('全局加载图片列表失败:', err);
      showToast('无法建立与平台的数据通信连接', 'error');
    }
  }, [showToast]);

  useEffect(() => {
    loadImagesList();
  }, [loadImagesList, refreshTrigger]);

  useWebSocket(loadImagesList);

  const triggerImageRefresh = () => {
    setRefreshTrigger(prev => prev + 1);
  };

  const handleImageSelected = (image) => {
    setSelectedImage(image);
    setActiveTab('labeler');
    showToast(`当前选定图像: ${image.filename}，进入标定流水线`, 'info');
  };

  const handleVideoSelected = (video) => {
    setSelectedVideo(video);
    setActiveTab('processor');
    showToast(`当前选定多媒体: ${video.filename}，已挂载视频算子`, 'info');
  };

  const handleImageProcessed = (processedAsset) => {
    triggerImageRefresh();
    if (processedAsset?.processed_image_id) {
      setSelectedImage({
        id: processedAsset.processed_image_id,
        filename: processedAsset.processed_filename,
        local_path: processedAsset.processed_image_path,
        status: 'unlabeled'
      });
    }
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
      {asyncServiceNotice && (
        <div className="offline-status-banner">
          <span className="offline-status-dot" />
          <span>警告: {asyncServiceNotice.message}</span>
        </div>
      )}

      <header className="glass-panel app-header">
        <div className="header-brand">
          <div className="header-logo-container">
            <Layers3 size={20} strokeWidth={2.2} color="var(--accent-color)" aria-hidden="true" />
          </div>
          <div>
            <h1 className="header-title">COLLECTIVE.AI 协同智能平台</h1>
            <span className="header-subtitle">
              持续数据集精选与训练准备流水线
            </span>
          </div>
        </div>

        <nav className="header-nav" aria-label="主功能导航">
          {NAV_TABS.map(({ id, label, Icon }) => {
            const isSelected = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                className={`${isSelected ? 'btn-primary' : 'btn-secondary'} header-nav-btn`}
                aria-current={isSelected ? 'page' : undefined}
              >
                <Icon
                  size={14}
                  strokeWidth={2.4}
                  className="header-nav-btn-icon"
                  aria-hidden="true"
                />
                {label}
              </button>
            );
          })}
        </nav>

        <div className="header-actions">
          <button
            type="button"
            onClick={() => setPerformanceMode(prev => !prev)}
            className={`perf-toggle-btn ${performanceMode ? 'active' : ''}`}
            title={performanceMode ? '关闭高性能简约模式' : '开启高性能简约模式'}
            aria-label={performanceMode ? '关闭高性能简约模式' : '开启高性能简约模式'}
          >
            <Zap
              size={16}
              fill={performanceMode ? 'var(--accent-color)' : 'none'}
              color="var(--accent-color)"
              strokeWidth={2.5}
              aria-hidden="true"
            />
          </button>

          <button
            type="button"
            onClick={() => setShowHealthPanel(prev => !prev)}
            className={`theme-toggle-btn ${showHealthPanel ? 'active' : ''}`}
            title={showHealthPanel ? '关闭系统健康大盘' : '开启系统健康大盘'}
            aria-label={showHealthPanel ? '关闭系统健康大盘' : '开启系统健康大盘'}
          >
            <HeartPulse
              size={16}
              color="var(--accent-color)"
              strokeWidth={2.5}
              className={`health-action-icon ${showHealthPanel ? 'active' : ''}`}
              aria-hidden="true"
            />
          </button>

          <button
            type="button"
            onClick={toggleTheme}
            className="theme-toggle-btn"
            title={theme === 'dark' ? '切换至浅色保护模式' : '切换至深色模式'}
            aria-label={theme === 'dark' ? '切换至浅色保护模式' : '切换至深色模式'}
          >
            {theme === 'dark' ? (
              <Sun size={16} color="var(--accent-color)" strokeWidth={2.5} aria-hidden="true" />
            ) : (
              <Moon size={16} color="var(--accent-color)" strokeWidth={2.5} aria-hidden="true" />
            )}
          </button>
        </div>
      </header>

      {showHealthPanel && (
        <div className="glass-panel health-panel-shell">
          <div className="health-panel-header">
            <span className="health-panel-title">
              TELEMETRY INTERCEPTOR & DIAGNOSTIC GATEWAY (系统健康自愈大盘)
            </span>
            <button
              type="button"
              onClick={() => setShowHealthPanel(false)}
              className="panel-close-btn"
            >
              [关闭]
            </button>
          </div>
          <SystemHealthPanel showToast={showToast} />
        </div>
      )}

      <CollaborationHUD images={images} onImageSelected={handleImageSelected} />

      <main className="app-main">
        <Suspense
          fallback={
            <div className="glass-panel app-loading-panel">
              [系统组件加载中...]
            </div>
          }
        >
          {activeTab === 'dashboard' && (
            <DashboardTab
              showToast={showToast}
              onNavigate={setActiveTab}
            />
          )}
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
              performanceMode={performanceMode}
            />
          )}
          {activeTab === 'activeLearning' && (
            <ActiveLearningDashboard
              onImageSelected={handleImageSelected}
              showToast={showToast}
            />
          )}
          {activeTab === 'archive' && (
            <ArchiveDashboard />
          )}
          {activeTab === 'model' && (
            <ModelTab
              showToast={showToast}
              showAlert={showAlert}
              showConfirm={showConfirm}
            />
          )}
        </Suspense>
      </main>

      <svg className="svg-filters">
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
