import React, { useState, useEffect, useRef } from 'react';
import CrawlerTab from './components/CrawlerTab';
import ProcessorTab from './components/ProcessorTab';
import LabelerTab from './components/LabelerTab';
import ModelTab from './components/ModelTab';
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

  // 全局 Toast 和 Dialog 状态
  const [toast, setToast] = useState(null);
  const [dialog, setDialog] = useState(null);

  const containerRef = useRef(null);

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
      </header>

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
