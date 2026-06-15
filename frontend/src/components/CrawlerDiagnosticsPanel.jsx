const STATUS_LABELS = {
  success: '已完成',
  empty: '未发现媒体',
  blocked: '策略拦截',
  error: '采集失败'
};

const STAGE_LABELS = {
  robots: 'robots 合规检查',
  fetch: '网页请求',
  extract: '媒体提取',
  browser: '浏览器渲染',
  download: '下载入库'
};

function resolveStatusClass(status) {
  if (status === 'success') return 'success';
  if (status === 'blocked') return 'blocked';
  if (status === 'error') return 'error';
  return 'neutral';
}

function formatRobotsStatus(robotsAllowed) {
  if (robotsAllowed === false) return 'robots 禁止';
  if (robotsAllowed === true) return '允许或未限制';
  return '未返回';
}

function formatBrowserFallback(browserFallbackUsed) {
  return browserFallbackUsed ? '已启用兜底' : '未使用';
}

function resolveSourcePreview(diagnostics) {
  return diagnostics.source_url_preview
    || diagnostics.assets?.map((asset) => asset.source_url).filter(Boolean).slice(0, 3)
    || [];
}

export default function CrawlerDiagnosticsPanel({ diagnostics }) {
  if (!diagnostics) return null;

  const status = diagnostics.status || 'empty';
  const stage = diagnostics.stage || 'extract';
  const statusClass = resolveStatusClass(status);
  const savedCount = Number.isFinite(Number(diagnostics.saved_count))
    ? Number(diagnostics.saved_count)
    : 0;
  const sourceCount = Number.isFinite(Number(diagnostics.source_count))
    ? Number(diagnostics.source_count)
    : diagnostics.assets?.length || 0;
  const duplicateContentCount = Number.isFinite(Number(diagnostics.duplicate_content_count))
    ? Number(diagnostics.duplicate_content_count)
    : diagnostics.assets?.filter((asset) => asset.duplicate_content).length || 0;
  const sourcePreview = resolveSourcePreview(diagnostics);

  return (
    <section className={`crawler-diagnostics-panel ${statusClass}`} aria-live="polite">
      <div className="crawler-diagnostics-header">
        <div>
          <span className="crawler-diagnostics-kicker">采集诊断</span>
          <h4>{STATUS_LABELS[status] || '诊断结果'}</h4>
        </div>
        <span className="crawler-diagnostics-stage">{STAGE_LABELS[stage] || stage}</span>
      </div>

      <p className="crawler-diagnostics-message">
        {diagnostics.message || '后端未返回详细说明。'}
      </p>

      <div className="crawler-diagnostics-grid">
        <div>
          <span>合规状态</span>
          <strong>{formatRobotsStatus(diagnostics.robots_allowed)}</strong>
        </div>
        <div>
          <span>动态页面</span>
          <strong>{formatBrowserFallback(diagnostics.browser_fallback_used)}</strong>
        </div>
        <div>
          <span>已保存资源</span>
          <strong>{savedCount}</strong>
        </div>
        <div>
          <span>来源记录</span>
          <strong>{sourceCount}</strong>
        </div>
        <div>
          <span>内容重复</span>
          <strong>{duplicateContentCount}</strong>
        </div>
      </div>

      {sourcePreview.length > 0 && (
        <div className="crawler-source-preview">
          <span>来源预览</span>
          {sourcePreview.map((sourceUrl) => (
            <code key={sourceUrl}>{sourceUrl}</code>
          ))}
        </div>
      )}

      {diagnostics.manifest_path && (
        <div className="crawler-manifest-path">
          <span>来源清单</span>
          <code>{diagnostics.manifest_path}</code>
        </div>
      )}

      {diagnostics.browser_error && (
        <p className="crawler-diagnostics-note">
          浏览器渲染兜底失败：{diagnostics.browser_error}
        </p>
      )}
    </section>
  );
}
