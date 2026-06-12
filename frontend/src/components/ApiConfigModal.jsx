import { useRef } from 'react';
import gsap from 'gsap';
import { useGSAP } from '@gsap/react';

/**
 * 云端大模型 API 密钥配置毛玻璃弹窗组件
 * 符合 SOLID 单一职责原则，将密钥配置表单逻辑高内聚化，融入 GSAP 物理平滑缓动。
 */
export default function ApiConfigModal({
  showConfigModal,
  setShowConfigModal,
  apiConfig,
  setApiConfig,
  saveConfigLoading,
  handleSaveApiSettings
}) {
  const containerRef = useRef(null);

  useGSAP(() => {
    if (showConfigModal && containerRef.current) {
      // 开启弹窗的平滑物理缓动入场动画
      gsap.fromTo(
        containerRef.current.querySelector('.dialog-panel'),
        { scale: 0.85, opacity: 0, y: -15 },
        { scale: 1, opacity: 1, y: 0, duration: 0.35, ease: 'power3.out' }
      );
      gsap.fromTo(
        containerRef.current,
        { backgroundColor: 'rgba(0,0,0,0)' },
        { backgroundColor: 'rgba(5, 8, 15, 0.65)', duration: 0.3 }
      );
    }
  }, [showConfigModal]);

  if (!showConfigModal) return null;

  return (
    <div className="dialog-overlay" ref={containerRef} style={{ backdropFilter: 'blur(8px)' }}>
      <div className="dialog-panel glass-panel labeler-config-dialog-panel" style={{ opacity: 0 }}>
        <div className="dialog-shimmer-bar"></div>

        <div className="dialog-header">
          <h4 className="dialog-title">云端大模型 API 密钥配置</h4>
        </div>

        <form onSubmit={handleSaveApiSettings}>
          <div className="dialog-body flex-column gap-12 labeler-config-body">
            <p className="labeler-config-desc">
              在此持久化配置各大模型服务商的 API 连接参数，保存后会自动合并保存至独立 keys 安全配置文件。
            </p>

            {/* OpenAI */}
            <div className="flex-column gap-10 labeler-config-group">
              <span className="labeler-config-group-title openai">OpenAI (gpt-4o) 代理配置</span>
              <input
                type="password"
                placeholder="API API Key (若已配置则显示隐藏掩码)"
                className="input-field labeler-config-input"
                value={apiConfig.openai_key}
                onChange={(e) => setApiConfig({ ...apiConfig, openai_key: e.target.value })}
              />
              <input
                type="text"
                placeholder="Base URL 代理域名 (例如: https://api.openai.com/v1)"
                className="input-field labeler-config-input"
                value={apiConfig.openai_url}
                onChange={(e) => setApiConfig({ ...apiConfig, openai_url: e.target.value })}
              />
              <input
                type="text"
                placeholder="默认调用的模型 ID (如 gpt-4o)"
                className="input-field labeler-config-input"
                value={apiConfig.openai_model}
                onChange={(e) => setApiConfig({ ...apiConfig, openai_model: e.target.value })}
              />
            </div>

            {/* Claude */}
            <div className="flex-column gap-10 labeler-config-group">
              <span className="labeler-config-group-title claude">Anthropic (Claude-3.5) 代理配置</span>
              <input
                type="password"
                placeholder="API API Key"
                className="input-field labeler-config-input"
                value={apiConfig.claude_key}
                onChange={(e) => setApiConfig({ ...apiConfig, claude_key: e.target.value })}
              />
              <input
                type="text"
                placeholder="Base URL 代理域名"
                className="input-field labeler-config-input"
                value={apiConfig.claude_url}
                onChange={(e) => setApiConfig({ ...apiConfig, claude_url: e.target.value })}
              />
              <input
                type="text"
                placeholder="模型 ID (如 claude-3-5-sonnet-20241022)"
                className="input-field labeler-config-input"
                value={apiConfig.claude_model}
                onChange={(e) => setApiConfig({ ...apiConfig, claude_model: e.target.value })}
              />
            </div>

            {/* Domestic */}
            <div className="flex-column gap-10 labeler-config-group">
              <span className="labeler-config-group-title domestic">国内视觉模型服务商代理配置</span>
              <input
                type="password"
                placeholder="API API Key"
                className="input-field labeler-config-input"
                value={apiConfig.domestic_key}
                onChange={(e) => setApiConfig({ ...apiConfig, domestic_key: e.target.value })}
              />
              <input
                type="text"
                placeholder="Base URL (例如阿里 DashScope 或 OneAPI 连接端)"
                className="input-field labeler-config-input"
                value={apiConfig.domestic_url}
                onChange={(e) => setApiConfig({ ...apiConfig, domestic_url: e.target.value })}
              />
              <input
                type="text"
                placeholder="模型 ID (例如 qwen-vl-max 或 deepseek-chat)"
                className="input-field labeler-config-input"
                value={apiConfig.domestic_model}
                onChange={(e) => setApiConfig({ ...apiConfig, domestic_model: e.target.value })}
              />
            </div>
          </div>

          <div className="dialog-footer">
            <button
              type="button"
              className="btn-secondary labeler-config-close-btn"
              onClick={() => setShowConfigModal(false)}
            >
              关闭
            </button>
            <button
              type="submit"
              className="btn-primary labeler-config-save-btn"
              disabled={saveConfigLoading}
            >
              {saveConfigLoading ? '正在保存...' : '确认保存配置'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
