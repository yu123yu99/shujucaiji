import React, { useState } from 'react';
import { gsap } from 'gsap';
import { apiService } from '../services/api';

/**
 * 局部高能无感图片懒加载卡片组件
 */
const LazyImage = ({ src, alt, className }) => {
  const [isIntersecting, setIsIntersecting] = useState(false);
  const [imageLoaded, setImageLoaded] = useState(false);
  const [ref, setRef] = useState(null);
  const imgRef = React.useRef(null);

  React.useEffect(() => {
    if (!ref) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setIsIntersecting(true);
        observer.unobserve(ref);
      }
    }, { rootMargin: '100px' });
    observer.observe(ref);
    return () => observer.disconnect();
  }, [ref]);

  const handleImageLoad = () => {
    setImageLoaded(true);
    if (imgRef.current) {
      gsap.fromTo(imgRef.current,
        { opacity: 0, scale: 1.05 },
        { opacity: 1, scale: 1, duration: 0.25, ease: 'power2.out', force3D: true }
      );
    }
  };

  return (
    <div ref={setRef} style={{ width: '100%', height: '100%', minHeight: '130px', display: 'flex', position: 'relative', overflow: 'hidden' }}>
      {isIntersecting && (
        <img
          ref={imgRef}
          src={src}
          alt={alt}
          className={className}
          onLoad={handleImageLoad}
          style={{
            opacity: imageLoaded ? 1 : 0,
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            display: 'block'
          }}
          onError={(e) => {
            e.currentTarget.style.display = 'none';
            const card = e.currentTarget.closest('.image-card') || e.currentTarget.parentElement;
            const fallback = card.querySelector('.crawler-image-fallback');
            if (fallback) fallback.style.display = 'flex';
            setImageLoaded(true);
          }}
        />
      )}
      {!imageLoaded && (
        <div
          className="shimmer-placeholder"
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: '100%',
            height: '100%',
            minHeight: '130px'
          }}
        >
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1" style={{ opacity: 0.25 }}>
            <rect x="3" y="3" width="18" height="18" rx="2" ry="2"/>
            <circle cx="8.5" cy="8.5" r="1.5"/>
            <polyline points="21 15 16 10 5 21"/>
          </svg>
        </div>
      )}
    </div>
  );
};

/**
 * 局部高能无感图片卡片懒渲染组件（实现纯前端画廊虚拟滚动）
 */
const LazyImageCard = ({ img, alMode, isLockedActive, onImageSelected }) => {
  const [isIntersecting, setIsIntersecting] = React.useState(false);
  const [ref, setRef] = React.useState(null);

  React.useEffect(() => {
    if (!ref) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setIsIntersecting(true);
        observer.unobserve(ref);
      }
    }, { rootMargin: '200px' });
    observer.observe(ref);
    return () => observer.disconnect();
  }, [ref]);

  if (!isIntersecting) {
    return (
      <div
        ref={setRef}
        className="image-card placeholder-card shimmer-placeholder"
        style={{
          minHeight: '160px',
          borderRadius: '8px',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '8px'
        }}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="rgba(217, 184, 108, 0.4)" strokeWidth="1.5">
          <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/>
          <polyline points="3.27 6.96 12 12.01 20.73 6.96"/>
          <line x1="12" y1="22.08" x2="12" y2="12"/>
        </svg>
        <span style={{ fontSize: '9px', color: 'rgba(217, 184, 108, 0.4)', fontFamily: 'monospace' }}>LOADING CELL...</span>
      </div>
    );
  }

  const isLocked = isLockedActive(img);

  return (
    <div
      ref={setRef}
      className={`image-card transition-item ${alMode ? 'al-recommended-card' : ''}`}
      onClick={(e) => {
        const card = e.currentTarget;
        gsap.timeline()
          .to(card, { scale: 0.94, duration: 0.08, ease: "power1.inOut" })
          .to(card, { scale: 1.03, duration: 0.12, ease: "back.out(1.7)" })
          .call(() => onImageSelected(img));
      }}
      onMouseMove={(e) => {
        const card = e.currentTarget;
        const rect = card.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        const xc = ((x / rect.width) - 0.5) * 2;
        const yc = ((y / rect.height) - 0.5) * 2;
        const rotateX = -yc * 12;
        const rotateY = xc * 12;
        card.style.transform = `perspective(900px) rotateX(${rotateX}deg) rotateY(${rotateY}deg) scale3d(1.018, 1.018, 1.018)`;
        card.style.boxShadow = `0 16px 34px rgba(0, 0, 0, 0.34)`;
        card.style.zIndex = '10';
      }}
      onMouseLeave={(e) => {
        const card = e.currentTarget;
        card.style.transform = `perspective(1000px) rotateX(0deg) rotateY(0deg) scale3d(1, 1, 1)`;
        card.style.boxShadow = alMode ? '0 10px 24px rgba(0, 0, 0, 0.22)' : 'none';
        card.style.zIndex = '1';
      }}
      style={{
        border: alMode ? '1px solid rgba(245, 158, 11, 0.4)' : '1px solid rgba(255,255,255,0.06)',
        boxShadow: alMode ? '0 10px 24px rgba(0, 0, 0, 0.22)' : 'none',
        position: 'relative',
        transition: 'transform 0.1s ease-out, box-shadow 0.1s ease-out',
        cursor: 'pointer',
        transformStyle: 'preserve-3d'
      }}
    >
      {isLocked && (
        <div
          className="lock-hud-badge animate-pulse"
          title={`正在被 ${img.locked_by} 编辑中 (双击可强制解除占用)`}
          style={{
            position: 'absolute',
            top: '8px',
            right: '8px',
            display: 'flex',
            alignItems: 'center',
            gap: '4px',
            background: 'rgba(239, 68, 68, 0.9)',
            color: '#ffffff',
            padding: '3px 8px',
            borderRadius: '4px',
            fontSize: '9px',
            fontWeight: 'bold',
            fontFamily: 'monospace',
            boxShadow: '0 8px 18px rgba(0, 0, 0, 0.28)',
            zIndex: 5
          }}
        >
          <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" style={{ marginRight: '2px' }}>
            <rect x="3" y="11" width="18" height="11" rx="2" ry="2"/>
            <path d="M7 11V7a5 5 0 0 1 10 0v4"/>
          </svg>
          <span>{img.locked_by}</span>
        </div>
      )}

      <LazyImage
        src={`/api/images/${img.id}/binary`}
        alt={img.filename}
        className="crawler-image-el"
        fallbackClass="crawler-image-fallback"
      />

      <div className="crawler-image-fallback">
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1">
          <rect x="3" y="3" width="18" height="18" rx="2" ry="2"/>
          <circle cx="8.5" cy="8.5" r="1.5"/>
          <polyline points="21 15 16 10 5 21"/>
        </svg>
        <span>{img.filename.substring(0, 10)}...</span>
      </div>

      <span className={`image-badge ${alMode ? 'badge-unlabeled' : (img.status === 'labeled' ? 'badge-labeled' : 'badge-unlabeled')}`} style={{ background: alMode ? '#f59e0b' : '' }}>
        {alMode ? '⚠️ 优先标注' : (img.status === 'labeled' ? '已标注' : '未标注')}
      </span>

      <button
        type="button"
        className="quick-tune-btn"
        onClick={(e) => {
          e.stopPropagation();
          const card = e.currentTarget.closest('.image-card');
          if (card) {
            gsap.timeline()
              .to(card, { scale: 0.94, duration: 0.08, ease: "power1.inOut" })
              .to(card, { scale: 1.03, duration: 0.12, ease: "back.out(1.7)" })
              .call(() => onImageSelected(img));
          } else {
            onImageSelected(img);
          }
        }}
      >
        🎯 去标定
      </button>
    </div>
  );
};

/**
 * 回收站图片懒渲染卡片组件
 */
const LazyTrashCard = ({ img, handleRestoreImage, handleDeleteImage, actionLoading }) => {
  const [isIntersecting, setIsIntersecting] = React.useState(false);
  const [ref, setRef] = React.useState(null);

  React.useEffect(() => {
    if (!ref) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setIsIntersecting(true);
        observer.unobserve(ref);
      }
    }, { rootMargin: '200px' });
    observer.observe(ref);
    return () => observer.disconnect();
  }, [ref]);

  if (!isIntersecting) {
    return (
      <div
        ref={setRef}
        className="image-card placeholder-card shimmer-placeholder"
        style={{
          minHeight: '190px',
          borderRadius: '8px',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '8px'
        }}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="rgba(239, 68, 68, 0.4)" strokeWidth="1.5">
          <polyline points="3 6 5 6 21 6"/>
          <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>
        </svg>
        <span style={{ fontSize: '9px', color: 'rgba(239, 68, 68, 0.4)', fontFamily: 'monospace' }}>TRASH CELL...</span>
      </div>
    );
  }

  return (
    <div className="image-card transition-item crawler-trash-card" ref={setRef}>
      <div className="crawler-trash-card-img-wrapper">
         <LazyImage
          src={`/api/images/${img.id}/binary`}
          alt={img.filename}
          className="crawler-trash-card-img"
          fallbackClass="crawler-image-fallback"
        />

        <div className="crawler-image-fallback">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1">
            <rect x="3" y="3" width="18" height="18" rx="2" ry="2"/>
            <circle cx="8.5" cy="8.5" r="1.5"/>
            <polyline points="21 15 16 10 5 21"/>
          </svg>
          <span>{img.filename.substring(0, 10)}...</span>
        </div>

        <span className="image-badge crawler-trash-badge">
          已过滤
        </span>
      </div>

      <div className="crawler-trash-actions">
        <button
          onClick={(e) => handleRestoreImage(e, img.id)}
          disabled={actionLoading}
          className="btn-secondary crawler-trash-btn-restore"
        >
          找回
        </button>
        <div className="crawler-trash-divider" />
        <button
          onClick={(e) => handleDeleteImage(e, img.id)}
          disabled={actionLoading}
          className="btn-secondary crawler-trash-btn-delete"
        >
          删除
        </button>
      </div>
    </div>
  );
};

/**
 * 抓取多媒体资产展示面板

 * 符合 SOLID 单一职责原则，将图片画廊、视频网络以及回收站数据展现进行统一封装与管理
 */
export default function AssetGallery({
  crawlMode,
  imgSubTab,
  setImgSubTab,
  activeImages,
  discardedImages,
  videos,
  loadImages,
  loadVideos,
  onImageSelected,
  onVideoSelected,
  handleRestoreImage,
  handleDeleteImage,
  actionLoading
}) {
  const [alMode, setAlMode] = useState(false);
  const [alLoading, setAlLoading] = useState(false);
  const [alRecommendations, setAlRecommendations] = useState([]);

  // 多人协作锁过滤状态与时间校验
  const [hideLocked, setHideLocked] = useState(false);

  const isLockedActive = (img) => {
    if (!img.locked_by) return false;
    if (!img.locked_at) return false;
    try {
      // 解析后端 DATETIME 字符串 (yyyy-MM-dd hh:mm:ss) 转换为物理 UTC 时间戳，防御时区时差
      const parts = img.locked_at.split(/[- :]/);
      const lockUtc = Date.UTC(
        parseInt(parts[0]),
        parseInt(parts[1]) - 1,
        parseInt(parts[2]),
        parseInt(parts[3]),
        parseInt(parts[4]),
        parseInt(parts[5])
      );
      const nowUtc = new Date().getTime();
      const elapsedSeconds = (nowUtc - lockUtc) / 1000;
      return elapsedSeconds > 0 && elapsedSeconds < 900; // 15分钟超时判定
    } catch (e) {
      return !!img.locked_by;
    }
  };

  const imagesToDisplay = alMode ? alRecommendations : activeImages;
  const filteredImages = imagesToDisplay.filter(img => {
    if (hideLocked && isLockedActive(img)) {
      return false;
    }
    return true;
  });

  // 切换列表或刷新时，执行 GSAP 级联滑入淡入动画
  React.useEffect(() => {
    const items = document.querySelectorAll(".transition-item");
    if (items.length > 0) {
      gsap.fromTo(items,
        { opacity: 0, y: 12, scale: 0.98 },
        { opacity: 1, y: 0, scale: 1, duration: 0.32, stagger: 0.015, ease: "power2.out", overwrite: "auto" }
      );
    }
  }, [filteredImages.length, discardedImages.length, videos.length, imgSubTab, crawlMode]);

  const handleActiveLearningClick = async () => {
    if (alMode) {
      setAlMode(false);
      return;
    }
    setAlLoading(true);
    try {
      const res = await apiService.getActiveLearningRecommendations();
      if (res.status === 'success' && res.recommendations) {
        setAlRecommendations(res.recommendations);
        setAlMode(true);
      }
    } catch (err) {
      console.error("主动学习推荐获取失败:", err);
    } finally {
      setAlLoading(false);
    }
  };

  return (
    <div className="double-bezel-outer">
      <div className="double-bezel-inner main-display-panel">
        <div className="crawler-grid-header">
          <div className="crawler-grid-header-left">
            <h3 className="crawler-grid-title">
              {crawlMode === 'image'
                ? (imgSubTab === 'library' ? `已抓取图片库 (${activeImages.length})` : `回收站 / 已过滤图片 (${discardedImages.length})`)
                : `已抓取视频库 (${videos.length})`}
            </h3>
            {crawlMode === 'image' && (
              <div className="tab-select-container">
                <button
                  type="button"
                  onClick={() => setImgSubTab('library')}
                  className={`tab-select-btn ${imgSubTab === 'library' ? 'active' : ''}`}
                  style={{ padding: '3px 10px', fontSize: '11px', borderRadius: '4px' }}
                >
                  图库大屏
                </button>
                <button
                  type="button"
                  onClick={() => setImgSubTab('trash')}
                  className={`tab-select-btn ${imgSubTab === 'trash' ? 'active' : ''}`}
                  style={{ padding: '3px 10px', fontSize: '11px', borderRadius: '4px' }}
                >
                  🗑️ 回收站
                </button>
              </div>
            )}
          </div>
          <div className="flex-row gap-10 align-center">
            {crawlMode === 'image' && imgSubTab === 'library' && (
              <button
                type="button"
                onClick={handleActiveLearningClick}
                className={`btn-secondary ${alMode ? 'active' : ''}`}
                style={{
                  padding: '6px 12px',
                  fontSize: '12px',
                  borderColor: alMode ? 'var(--accent-color)' : '',
                  color: alMode ? 'var(--accent-color)' : '',
                  boxShadow: 'none'
                }}
                disabled={alLoading}
              >
                {alLoading ? '正在计算推荐...' : alMode ? '显示全量图库' : '主动学习推荐'}
              </button>
            )}

            {crawlMode === 'image' && imgSubTab === 'library' && (
              <label
                className="toggle-switch-label flex-row align-center font-monospace"
                style={{
                  fontSize: '11px',
                  color: 'rgba(255,255,255,0.6)',
                  cursor: 'pointer',
                  border: '1px solid rgba(255,255,255,0.08)',
                  padding: '5px 10px',
                  borderRadius: '6px',
                  background: 'rgba(255,255,255,0.02)',
                  userSelect: 'none'
                }}
              >
                <input
                  type="checkbox"
                  checked={hideLocked}
                  onChange={(e) => setHideLocked(e.target.checked)}
                  style={{ marginRight: '6px', cursor: 'pointer' }}
                />
                <span>隐藏占用</span>
              </label>
            )}

            <button
              onClick={crawlMode === 'image' ? loadImages : loadVideos}
              className="btn-secondary"
              style={{ padding: '6px 12px', fontSize: '12px' }}
            >
              刷新数据
            </button>
          </div>
        </div>

        {crawlMode === 'image' ? (
          imgSubTab === 'library' ? (
            filteredImages.length === 0 ? (
              <div className="crawler-empty-panel">
                <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1" className="crawler-empty-icon">
                  <rect x="3" y="3" width="18" height="18" rx="2" ry="2"/>
                  <circle cx="8.5" cy="8.5" r="1.5"/>
                  <polyline points="21 15 16 10 5 21"/>
                </svg>
                {alMode ? '暂无急需标注的图像建议。系统对当前所有未标注样本的把握度较高！' : '暂无数据或被过滤。请在左侧输入网址开始采集。'}
              </div>
            ) : (
              <div className="resource-grid" style={{ perspective: '1000px' }}>
                {filteredImages.map((img) => (
                  <LazyImageCard
                    key={img.id}
                    img={img}
                    alMode={alMode}
                    isLockedActive={isLockedActive}
                    onImageSelected={onImageSelected}
                  />
                ))}
              </div>
            )
          ) : (
            discardedImages.length === 0 ? (
              <div className="crawler-empty-panel">
                <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1" className="crawler-empty-icon" style={{ opacity: 0.5 }}>
                  <rect x="3" y="3" width="18" height="18" rx="2" ry="2"/>
                  <line x1="9" y1="17" x2="9" y2="12" />
                  <line x1="12" y1="17" x2="12" y2="9" />
                  <line x1="15" y1="17" x2="15" y2="14" />
                </svg>
                数据清洗回收站空空如也
              </div>
            ) : (
              <div className="resource-grid">
                {discardedImages.map((img) => (
                  <LazyTrashCard
                    key={img.id}
                    img={img}
                    handleRestoreImage={handleRestoreImage}
                    handleDeleteImage={handleDeleteImage}
                    actionLoading={actionLoading}
                  />
                ))}
              </div>
            )
          )
        ) : (
          videos.length === 0 ? (
            <div className="crawler-empty-panel">
              <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1" className="crawler-empty-icon">
                <polygon points="23 7 16 12 23 17 23 7"/>
                <rect x="1" y="5" width="15" height="14" rx="2" ry="2"/>
              </svg>
              暂无视频数据，请在左侧输入网址开始采集视频
            </div>
          ) : (
            <div className="video-resource-grid">
              {videos.map((vid, idx) => (
                <div
                  key={idx}
                  className="video-card transition-item"
                  onClick={() => onVideoSelected(vid)}
                >
                  <div className="crawler-video-card-inner">
                    <div className="flex-row align-center gap-10">
                      <div className="crawler-video-icon-wrapper">
                        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                          <polygon points="23 7 16 12 23 17 23 7"/>
                          <rect x="1" y="5" width="15" height="14" rx="2" ry="2"/>
                        </svg>
                      </div>
                      <div className="crawler-video-info">
                        <span className="crawler-video-title">
                          {vid.filename}
                        </span>
                        <span className="crawler-video-subtitle">
                          切帧/流预处理源
                        </span>
                      </div>
                    </div>

                    <div className="crawler-video-bottom">
                      <span className="crawler-video-size">
                        {(vid.size_mb || 0).toFixed(1)} MB
                      </span>
                      <span className="crawler-video-action-hint">
                        去处理 &rarr;
                      </span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )
        )}
      </div>
    </div>
  );
}
