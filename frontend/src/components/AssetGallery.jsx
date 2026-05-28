import React from 'react';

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
          <button 
            onClick={crawlMode === 'image' ? loadImages : loadVideos} 
            className="btn-secondary" 
            style={{ padding: '6px 12px', fontSize: '12px' }}
          >
            刷新数据
          </button>
        </div>

        {crawlMode === 'image' ? (
          imgSubTab === 'library' ? (
            activeImages.length === 0 ? (
              <div className="crawler-empty-panel">
                <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1" className="crawler-empty-icon">
                  <rect x="3" y="3" width="18" height="18" rx="2" ry="2"/>
                  <circle cx="8.5" cy="8.5" r="1.5"/>
                  <polyline points="21 15 16 10 5 21"/>
                </svg>
                暂无抓取数据，请在左侧输入网址开始采集
              </div>
            ) : (
              <div className="resource-grid">
                {activeImages.map((img) => (
                  <div 
                    key={img.id} 
                    className="image-card transition-item"
                    onClick={() => onImageSelected(img)}
                  >
                    <img
                      src={`/api/images/${img.id}/binary`}
                      alt={img.filename}
                      className="crawler-image-el"
                      onError={(e) => {
                        e.target.style.display = 'none';
                        e.currentTarget.parentElement.querySelector('.crawler-image-fallback').style.display = 'flex';
                      }}
                    />
                    
                    <div className="crawler-image-fallback">
                      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1">
                        <rect x="3" y="3" width="18" height="18" rx="2" ry="2"/>
                        <circle cx="8.5" cy="8.5" r="1.5"/>
                        <polyline points="21 15 16 10 5 21"/>
                      </svg>
                      <span>{img.filename.substring(0, 10)}...</span>
                    </div>

                    <span className={`image-badge ${img.status === 'labeled' ? 'badge-labeled' : 'badge-unlabeled'}`}>
                      {img.status === 'labeled' ? '已标注' : '未标注'}
                    </span>
                  </div>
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
                  <div 
                    key={img.id} 
                    className="image-card transition-item crawler-trash-card"
                  >
                    <div className="crawler-trash-card-img-wrapper">
                      <img
                        src={`/api/images/${img.id}/binary`}
                        alt={img.filename}
                        className="crawler-trash-card-img"
                        onError={(e) => {
                          e.target.style.display = 'none';
                          e.currentTarget.parentElement.querySelector('.crawler-image-fallback').style.display = 'flex';
                        }}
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

                    {/* 回收站操作条 */}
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
