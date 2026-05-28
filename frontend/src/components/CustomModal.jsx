import React, { useEffect, useState, useRef } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';

/**
 * 优雅的毛玻璃 Toast 提示组件
 */
export function CustomToast({ toast, onClose }) {
  const containerRef = useRef(null);
  useEffect(() => {
    if (toast) {
      const timer = setTimeout(() => {
        onClose();
      }, 3000);
      return () => clearTimeout(timer);
    }
  }, [toast, onClose]);

  useGSAP(() => {
    if (toast) {
      gsap.fromTo(".custom-toast", 
        { y: 35, opacity: 0, scale: 0.95 },
        { y: 0, opacity: 1, scale: 1, duration: 0.35, ease: "power3.out" }
      );
    }
  }, { dependencies: [toast], scope: containerRef });

  if (!toast) return null;

  const getIcon = () => {
    switch (toast.type) {
      case 'success':
        return (
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" style={{ color: 'var(--success)' }}>
            <polyline points="20 6 9 17 4 12" />
          </svg>
        );
      case 'error':
        return (
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" style={{ color: 'var(--danger)' }}>
            <circle cx="12" cy="12" r="10" />
            <line x1="15" y1="9" x2="9" y2="15" />
            <line x1="9" y1="9" x2="15" y2="15" />
          </svg>
        );
      default:
        return (
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" style={{ color: 'var(--info)' }}>
            <circle cx="12" cy="12" r="10" />
            <line x1="12" y1="16" x2="12" y2="12" />
            <line x1="12" y1="8" x2="12.01" y2="8" />
          </svg>
        );
    }
  };

  return (
    <div ref={containerRef} style={{ display: 'contents' }}>
      <div className={`custom-toast toast-${toast.type}`}>
        <div className="toast-icon">{getIcon()}</div>
        <div className="toast-content">{toast.message}</div>
        <button className="toast-close" onClick={onClose}>
          &times;
        </button>
      </div>
    </div>
  );
}

/**
 * 优雅的毛玻璃对话框（替换 Alert/Confirm/Prompt）
 */
export function CustomDialog({ dialog }) {
  const [inputValue, setInputValue] = useState('');
  const containerRef = useRef(null);

  useEffect(() => {
    if (dialog && dialog.type === 'prompt') {
      setInputValue(dialog.defaultValue || '');
    }
  }, [dialog]);

  useGSAP(() => {
    if (dialog) {
      gsap.fromTo(".dialog-overlay", 
        { opacity: 0 },
        { opacity: 1, duration: 0.25, ease: "power2.out" }
      );
      gsap.fromTo(".dialog-panel", 
        { scale: 0.9, y: 30, opacity: 0 },
        { scale: 1, y: 0, opacity: 1, duration: 0.4, ease: "back.out(1.6)" }
      );
    }
  }, { dependencies: [dialog], scope: containerRef });

  if (!dialog) return null;

  const handleSubmit = (e) => {
    e.preventDefault();
    dialog.onConfirm(inputValue);
  };

  return (
    <div ref={containerRef} style={{ display: 'contents' }}>
      <div className="dialog-overlay">
        <div className="dialog-panel glass-panel">
          {/* 顶部流光条 */}
          <div className="dialog-shimmer-bar"></div>
          
          <div className="dialog-header">
            <h4 className="dialog-title">{dialog.title}</h4>
          </div>
          
          <div className="dialog-body">
            <p className="dialog-message">{dialog.message}</p>
            {dialog.type === 'prompt' && (
              <form onSubmit={handleSubmit} style={{ marginTop: '16px' }}>
                <input
                  type="text"
                  autoFocus
                  className="input-field dialog-input"
                  value={inputValue}
                  onChange={(e) => setInputValue(e.target.value)}
                  placeholder="请输入内容..."
                />
              </form>
            )}
          </div>
          
          <div className="dialog-footer">
            {dialog.type !== 'alert' && (
              <button
                type="button"
                className="btn-secondary"
                onClick={dialog.onCancel}
                style={{ padding: '8px 16px', fontSize: '13px' }}
              >
                取消
              </button>
            )}
            <button
              type="button"
              className="btn-primary"
              onClick={() => dialog.onConfirm(dialog.type === 'prompt' ? inputValue : true)}
              style={{ padding: '8px 16px', fontSize: '13px' }}
            >
              确认
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
