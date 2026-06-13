import { createContext, useCallback, useContext, useMemo, useState } from 'react';
import { CustomToast, CustomDialog } from '../components/CustomModal';

// 创建全局 UI 状态上下文
const StatusContext = createContext(null);

export function StatusProvider({ children }) {
  const [toast, setToast] = useState(null);
  const [dialog, setDialog] = useState(null);

  // 1. 全局轻量 Toast 唤起
  const showToast = useCallback((message, type = 'info') => {
    setToast({ message, type });
  }, []);

  // 2. 全局确认框/提示框机制
  const showAlert = useCallback((title, message, onConfirm) => {
    setDialog({
      type: 'alert',
      title,
      message,
      onConfirm: () => {
        setDialog(null);
        if (onConfirm) onConfirm();
      }
    });
  }, []);

  const showConfirm = useCallback((title, message, onConfirm, onCancel) => {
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
  }, []);

  const showPrompt = useCallback((title, message, defaultValue, onConfirm, onCancel) => {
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
  }, []);

  // 打包导出 UI 接口
  const contextValue = useMemo(() => ({
    showToast,
    showAlert,
    showConfirm,
    showPrompt
  }), [showToast, showAlert, showConfirm, showPrompt]);

  return (
    <StatusContext.Provider value={contextValue}>
      {children}

      {/* 统一的全局自定义弹窗和 Toast 实体渲染底座 */}
      <CustomToast toast={toast} onClose={() => setToast(null)} />
      <CustomDialog dialog={dialog} />
    </StatusContext.Provider>
  );
}

// 统一对外暴露的 React 19 / 18 自定义 Hook
export function useStatus() {
  const context = useContext(StatusContext);
  if (!context) {
    // 降级兜底方案，即使组件由于开发失误被放置在 Provider 之外，也能维持基本功能的空调用不崩溃
    return {
      showToast: (msg, type) => console.warn(`[StatusContext] Provider missing. Toast: ${msg} (${type})`),
      showAlert: (t, m, cb) => { console.warn(`[StatusContext] Provider missing. Alert: ${m}`); if(cb) cb(); },
      showConfirm: (t, m, cb) => { console.warn(`[StatusContext] Provider missing. Confirm: ${m}`); if(cb) cb(); },
      showPrompt: (t, m, d, cb) => { console.warn(`[StatusContext] Provider missing. Prompt: ${m}`); if(cb) cb(""); }
    };
  }
  return context;
}
