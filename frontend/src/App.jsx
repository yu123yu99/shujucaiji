import { useState, useEffect, useRef, useCallback, Suspense, lazy } from 'react';
import {
  Archive,
  BrainCircuit,
  Gauge,
  Globe2,
  HeartPulse,
  Layers3,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  PenTool,
  WandSparkles,
  X,
  Zap
} from 'lucide-react';
import CollaborationHUD from './components/CollaborationHUD';
import DashboardTab from './components/DashboardTab';
import { useWebSocket } from './hooks/useWebSocket';
import { apiService } from './services/api';
import { useStatus } from './context/StatusContext';
import { getAsyncServiceNotice } from './utils/systemStatus';
import './App.css';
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

const NAV_COLLAPSED_STORAGE_KEY = 'platform.navigation.collapsed';

function getInitialNavigationCollapsed() {
  if (typeof window === 'undefined') return false;
  const storedValue = window.localStorage.getItem(NAV_COLLAPSED_STORAGE_KEY);
  if (storedValue !== null) return storedValue === 'true';
  return window.innerWidth < 1440;
}

export default function App() {
  const [activeTab, setActiveTab] = useState('dashboard');
  const [selectedImage, setSelectedImage] = useState(null);
  const [selectedVideo, setSelectedVideo] = useState(null);
  const [images, setImages] = useState([]);
  const [refreshTrigger, setRefreshTrigger] = useState(0);
  const [asyncServiceNotice, setAsyncServiceNotice] = useState(null);
  const [performanceMode, setPerformanceMode] = useState(false);
  const [showHealthPanel, setShowHealthPanel] = useState(false);
  const [navigationCollapsed, setNavigationCollapsed] = useState(getInitialNavigationCollapsed);
  const [mobileNavigationOpen, setMobileNavigationOpen] = useState(false);

  const { showToast, showAlert, showConfirm, showPrompt } = useStatus();
  const containerRef = useRef(null);

  useEffect(() => {
    document.body.setAttribute('data-theme', 'dark');
  }, []);

  useEffect(() => {
    window.localStorage.setItem(NAV_COLLAPSED_STORAGE_KEY, String(navigationCollapsed));
  }, [navigationCollapsed]);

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

  const activeNavigation = NAV_TABS.find((item) => item.id === activeTab) || NAV_TABS[0];
  const navigateTo = (tabId) => {
    setActiveTab(tabId);
    setMobileNavigationOpen(false);
  };

  return (
    <div
      ref={containerRef}
      className={`app-shell ${navigationCollapsed ? 'is-collapsed' : 'is-expanded'}`}
      data-mobile-navigation={mobileNavigationOpen ? 'open' : 'closed'}
    >
      <aside className="app-sidebar">
        <div className="sidebar-brand">
          <span className="sidebar-brand-mark" aria-hidden="true">
            <Layers3 size={20} strokeWidth={2.2} />
          </span>
          <span className="sidebar-brand-copy">
            <strong>数据采集平台</strong>
            <small>训练准备工作台</small>
          </span>
          <button
            type="button"
            className="sidebar-mobile-close"
            onClick={() => setMobileNavigationOpen(false)}
            aria-label="关闭导航"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <nav className="sidebar-navigation" aria-label="主功能导航">
          {NAV_TABS.map(({ id, label, Icon }) => {
            const isSelected = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => navigateTo(id)}
                className={`sidebar-navigation-item ${isSelected ? 'is-active' : ''}`}
                aria-current={isSelected ? 'page' : undefined}
                title={navigationCollapsed ? label : undefined}
              >
                <Icon size={18} strokeWidth={2} aria-hidden="true" />
                <span>{label}</span>
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-status" title="平台本地服务运行状态">
            <span className="sidebar-status-dot" />
            <span>本地服务正常</span>
          </div>
          <button
            type="button"
            className="sidebar-collapse-button"
            onClick={() => setNavigationCollapsed((current) => !current)}
            aria-expanded={!navigationCollapsed}
            aria-label={navigationCollapsed ? '展开主导航' : '收起主导航'}
          >
            {navigationCollapsed ? (
              <PanelLeftOpen size={18} aria-hidden="true" />
            ) : (
              <PanelLeftClose size={18} aria-hidden="true" />
            )}
            <span>{navigationCollapsed ? '展开' : '收起导航'}</span>
          </button>
        </div>
      </aside>

      {mobileNavigationOpen && (
        <button
          type="button"
          className="mobile-navigation-backdrop"
          onClick={() => setMobileNavigationOpen(false)}
          aria-label="关闭导航"
        />
      )}

      <section className="app-workspace">
        <header className="app-header">
          <button
            type="button"
            className="mobile-navigation-trigger"
            onClick={() => setMobileNavigationOpen(true)}
            aria-label="打开主导航"
          >
            <Menu size={19} aria-hidden="true" />
          </button>
          <div className="page-heading">
            <span>数据准备流程</span>
            <h1>{activeNavigation.label}</h1>
          </div>
          <div className="header-actions">
            <button
              type="button"
              onClick={() => setPerformanceMode((current) => !current)}
              className={`app-icon-button ${performanceMode ? 'is-active' : ''}`}
              title={performanceMode ? '关闭高性能模式' : '开启高性能模式'}
              aria-label={performanceMode ? '关闭高性能模式' : '开启高性能模式'}
            >
              <Zap size={17} fill={performanceMode ? 'currentColor' : 'none'} aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => setShowHealthPanel(true)}
              className={`app-icon-button ${showHealthPanel ? 'is-active' : ''}`}
              title="查看系统健康"
              aria-label="查看系统健康"
            >
              <HeartPulse size={18} aria-hidden="true" />
            </button>
          </div>
        </header>

        {asyncServiceNotice && (
          <div className="offline-status-banner" role="status">
            <span className="offline-status-dot" />
            <span>{asyncServiceNotice.message}</span>
          </div>
        )}

        <CollaborationHUD images={images} onImageSelected={handleImageSelected} />

        <main className="app-main workspace-page">
          <Suspense fallback={<div className="app-loading-panel">正在加载工作区...</div>}>
            {activeTab === 'dashboard' && (
              <DashboardTab showToast={showToast} onNavigate={setActiveTab} />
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
              <ActiveLearningDashboard onImageSelected={handleImageSelected} showToast={showToast} />
            )}
            {activeTab === 'archive' && <ArchiveDashboard />}
            {activeTab === 'model' && (
              <ModelTab showToast={showToast} showAlert={showAlert} showConfirm={showConfirm} />
            )}
          </Suspense>
        </main>
      </section>

      {showHealthPanel && (
        <>
          <button
            type="button"
            className="health-drawer-backdrop"
            onClick={() => setShowHealthPanel(false)}
            aria-label="关闭系统健康面板"
          />
          <aside className="health-drawer" aria-label="系统健康面板">
            <header className="health-drawer-header">
              <div>
                <span>运行状态</span>
                <h2>系统健康</h2>
              </div>
              <button
                type="button"
                className="app-icon-button"
                onClick={() => setShowHealthPanel(false)}
                aria-label="关闭系统健康面板"
              >
                <X size={18} aria-hidden="true" />
              </button>
            </header>
            <div className="health-drawer-content workspace-scroll-region">
              <SystemHealthPanel showToast={showToast} />
            </div>
          </aside>
        </>
      )}
    </div>
  );
}
