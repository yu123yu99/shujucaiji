import { useRef } from 'react';
import gsap from 'gsap';
import { useGSAP } from '@gsap/react';

/**
 * 快捷键全局 HUD 指示大盘
 * 引入 GSAP 缓动逻辑，将三元挂载重构为常驻 DOM 节点加弹性位移/淡入淡出动效，融入毛玻璃视觉。
 */
export default function KeyboardHelperHUD({
  showKeyboardHelp,
  setShowKeyboardHelp,
  taskType
}) {
  const buttonRef = useRef(null);
  const panelRef = useRef(null);

  useGSAP(() => {
    // 1. 当折叠面板激活展开时
    if (showKeyboardHelp) {
      // 隐藏圆形按钮
      gsap.to(buttonRef.current, {
        scale: 0.7,
        opacity: 0,
        pointerEvents: 'none',
        duration: 0.25,
        ease: 'power2.in'
      });
      // 弹性拉出快捷键大盘
      gsap.fromTo(panelRef.current,
        { scale: 0.8, opacity: 0, y: 15, pointerEvents: 'none', display: 'none' },
        { scale: 1, opacity: 1, y: 0, pointerEvents: 'auto', display: 'block', duration: 0.4, ease: 'back.out(1.4)' }
      );
    } else {
      // 2. 当面板收回时
      // 收回快捷键大盘
      gsap.to(panelRef.current, {
        scale: 0.8,
        opacity: 0,
        y: 10,
        pointerEvents: 'none',
        duration: 0.3,
        ease: 'power2.in',
        onComplete: () => {
          if (panelRef.current) panelRef.current.style.display = 'none';
        }
      });
      // 弹出圆形触发按钮
      gsap.fromTo(buttonRef.current,
        { scale: 0.7, opacity: 0 },
        { scale: 1, opacity: 1, pointerEvents: 'auto', duration: 0.35, ease: 'back.out(1.5)' }
      );
    }
  }, [showKeyboardHelp]);

  return (
    <div
      className="keyboard-hud-container"
      style={{
        position: 'fixed',
        bottom: '20px',
        left: '20px',
        zIndex: 1000,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'flex-start'
      }}
    >
      {/* ⌨️ 触发圆形按钮 */}
      <button
        ref={buttonRef}
        onClick={() => setShowKeyboardHelp(true)}
        className="btn-secondary"
        style={{
          width: '40px',
          height: '40px',
          borderRadius: '50%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontSize: '18px',
          background: '#090d16',
          border: '1.5px solid var(--accent-color)',
          boxShadow: '0 0 10px rgba(16, 185, 129, 0.4), inset 0 1px 0 rgba(255,255,255,0.05)',
          cursor: 'pointer'
        }}
        title="查看快捷键面板"
      >
        ⌨️
      </button>

      {/* 快捷键毛玻璃参数展示面板 */}
      <div
        ref={panelRef}
        style={{
          background: 'rgba(5, 7, 12, 0.92)',
          border: '1.5px solid var(--accent-color)',
          boxShadow: '0 8px 32px 0 rgba(0, 0, 0, 0.5), 0 0 15px rgba(16, 185, 129, 0.2)',
          borderRadius: '10px',
          padding: '12px 16px',
          backdropFilter: 'blur(10px)',
          position: 'absolute',
          bottom: 0,
          left: 0,
          width: '200px',
          display: 'none',
          transformOrigin: 'bottom left'
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px', borderBottom: '1px solid rgba(255,255,255,0.08)', paddingBottom: '6px' }}>
          <span style={{ fontWeight: 'bold', color: 'var(--accent-color)', fontSize: '12px' }}>⌨️ 快捷键面板</span>
          <button
            onClick={() => setShowKeyboardHelp(false)}
            style={{
              background: 'none',
              border: 'none',
              color: '#94a3b8',
              cursor: 'pointer',
              fontSize: '14px',
              padding: '0 4px'
            }}
          >
            ✕
          </button>
        </div>
        <div className="keyboard-hud-grid" style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
          <div className="keyboard-hud-row"><kbd>Space</kbd> <span>保存标注</span></div>
          <div className="keyboard-hud-row"><kbd>Tab</kbd> <span>切换类别</span></div>
          <div className="keyboard-hud-row"><kbd>A</kbd> / <kbd>←</kbd> <span>上一张</span></div>
          <div className="keyboard-hud-row"><kbd>D</kbd> / <kbd>→</kbd> <span>下一张</span></div>
          <div className="keyboard-hud-row"><kbd>Ctrl</kbd>+<kbd>Z</kbd> <span>撤销顶点</span></div>
          {taskType === 'segmentation' && (
            <div className="keyboard-hud-row"><kbd>Enter</kbd> <span>闭合多边形</span></div>
          )}
        </div>
      </div>
    </div>
  );
}
