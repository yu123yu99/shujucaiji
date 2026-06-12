import { useState } from 'react';
import './CollaborationHUD.css';


const getAvatarColor = (name) => {
  let hash = 0;
  for (let i = 0; i < name.length; i++) {
    hash = name.charCodeAt(i) + ((hash << 5) - hash);
  }
  const colors = [
    '#f43f5e', // Rose
    '#00f6ff', // Cyan
    '#a855f7', // Purple
    '#10b981', // Emerald
    '#f59e0b', // Amber
    '#ec4899'  // Pink
  ];
  return colors[Math.abs(hash) % colors.length];
};

const getInitials = (name) => {
  if (!name) return '??';
  const clean = name.replace(/[^a-zA-Z0-9]/g, '');
  if (clean.length === 0) return 'US';
  return clean.substring(0, 2).toUpperCase();
};

export default function CollaborationHUD({ images, onImageSelected }) {
  const [hoveredLockId, setHoveredLockId] = useState(null);
  const lockedImages = images.filter(img => img.locked_by);

  return (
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
        <div className="collaboration-avatars-container">
          {lockedImages.map(img => {
            const color = getAvatarColor(img.locked_by);
            const initials = getInitials(img.locked_by);
            const isHovered = hoveredLockId === img.id;

            return (
              <div
                key={img.id}
                className="collaboration-avatar-wrapper"
                onMouseEnter={() => setHoveredLockId(img.id)}
                onMouseLeave={() => setHoveredLockId(null)}
                onClick={() => onImageSelected && onImageSelected(img)}
              >
                {/* Figma 风格的彩圈头像气泡 */}
                <div
                  className="collaboration-avatar-bubble"
                  style={{
                    backgroundColor: color,
                    boxShadow: `0 0 10px ${color}40, inset 0 1px 0 rgba(255,255,255,0.2)`
                  }}
                >
                  {initials}
                </div>

                {/* LIVE 炫酷呼吸标志 */}
                <span className="collaboration-avatar-live-indicator" style={{ backgroundColor: color }} />

                {/* GSAP 悬浮卡片 */}
                {isHovered && (
                  <div className="collaboration-avatar-card glass-panel">
                    <div className="collaboration-card-header">
                      <span className="collaboration-live-tag" style={{ color: color, borderColor: color }}>● LIVE VIEW</span>
                      <span className="collaboration-card-user">{img.locked_by}</span>
                    </div>
                    <div className="collaboration-card-body">
                      <img src={`/api/images/${img.id}/binary`} alt="" className="collaboration-card-thumb" />
                      <div className="collaboration-card-details">
                        <span className="collaboration-detail-title">{img.filename.substring(0, 15)}...</span>
                        <span className="collaboration-detail-desc">
                          类别: <b style={{ color: '#22d3ee' }}>{img.lock_annotation_type || '通用'}</b>
                        </span>
                        <span className="collaboration-detail-time">
                          时间: {img.locked_at ? new Date(img.locked_at).toLocaleTimeString() : '刚刚'}
                        </span>
                      </div>
                    </div>
                    <div className="collaboration-card-footer" style={{ borderTop: `1px solid ${color}20` }}>
                      🚀 点击气泡瞬间切换至该标注
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
