import { buildCrawlerFailureSummary } from '../utils/crawlerDiagnostics';
import { buildCrawlerResolverSummary } from '../utils/crawlerResolverOptions';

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
  metadata: '公共元数据',
  quality_filter: '质量过滤',
  download: '下载入库',
  source_governance: '来源授权检查'
};

const AUTHORIZATION_LABELS = {
  unknown: '待确认',
  permission_granted: '已获得授权',
  public_domain: '公有领域',
  licensed: '许可协议允许',
  robots_allowed_only: '仅 robots 允许'
};

const INTENDED_USE_LABELS = {
  training_dataset: '模型训练数据集',
  research: '研究验证',
  evaluation: '模型评估',
  archive: '归档留存'
};

const BROWSER_PROBE_STATUS_LABELS = {
  completed: '已完成',
  unavailable: '不可用',
  not_used: '未使用'
};

const BROWSER_PROBE_SOURCE_LABELS = {
  rendered_dom: '渲染 DOM',
  sniffed_media: '响应嗅探',
  network_resource: '网络资源'
};

const SITE_PROFILE_SOURCE_LABELS = {
  config: '配置',
  database: '站点库',
  preflight: '预检沉淀'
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
  return browserFallbackUsed ? '已使用浏览器' : '未使用';
}

function formatSourceGovernance(sourceGovernance) {
  if (!sourceGovernance) return '未记录';
  const authorization = AUTHORIZATION_LABELS[sourceGovernance.authorization_status]
    || sourceGovernance.authorization_status
    || '待确认';
  const intendedUse = INTENDED_USE_LABELS[sourceGovernance.intended_use]
    || sourceGovernance.intended_use
    || '模型训练数据集';
  return `${authorization} / ${intendedUse}`;
}

function resolveSourcePreview(diagnostics) {
  return diagnostics.source_url_preview
    || diagnostics.assets?.map((asset) => asset.source_url).filter(Boolean).slice(0, 3)
    || [];
}

function toFiniteNumber(value, fallback = 0) {
  return Number.isFinite(Number(value)) ? Number(value) : fallback;
}

function formatSiteProfileSource(source) {
  return SITE_PROFILE_SOURCE_LABELS[source] || source || '未知来源';
}

export default function CrawlerDiagnosticsPanel({ diagnostics }) {
  if (!diagnostics) return null;

  const status = diagnostics.status || 'empty';
  const stage = diagnostics.stage || 'extract';
  const statusClass = resolveStatusClass(status);
  const savedCount = toFiniteNumber(diagnostics.saved_count);
  const sourceCount = toFiniteNumber(diagnostics.source_count, diagnostics.assets?.length || 0);
  const duplicateContentCount = toFiniteNumber(
    diagnostics.duplicate_content_count,
    diagnostics.assets?.filter((asset) => asset.duplicate_content).length || 0
  );
  const pagesVisited = toFiniteNumber(diagnostics.pages_visited);
  const sourcePreview = resolveSourcePreview(diagnostics);
  const browserProbe = diagnostics.browser_probe;
  const browserProbePreview = Array.isArray(browserProbe?.candidate_preview)
    ? browserProbe.candidate_preview
    : [];
  const appliedSiteProfile = diagnostics.applied_site_profile;
  const assetCatalog = diagnostics.asset_catalog;
  const failureSummary = buildCrawlerFailureSummary(diagnostics);
  const archiveMetadata = diagnostics.archive_metadata;
  const resolverSummary = buildCrawlerResolverSummary(diagnostics);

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

      {failureSummary && (
        <div className="crawler-failure-guidance" data-reason-code={failureSummary.code}>
          <div>
            <span>主要原因</span>
            <strong>{failureSummary.label}</strong>
          </div>
          {failureSummary.nextAction && <p>{failureSummary.nextAction}</p>}
          <dl>
            <dt>失败事件</dt>
            <dd>{failureSummary.eventCount}</dd>
            <dt>质量过滤</dt>
            <dd>{failureSummary.qualityFilteredCount}</dd>
          </dl>
        </div>
      )}

      {appliedSiteProfile && (
        <div className="crawler-applied-profile">
          <div>
            <span>
              {appliedSiteProfile.auto_applied ? '自动应用站点规则' : '指定站点规则'}
            </span>
            <strong>{appliedSiteProfile.label || appliedSiteProfile.id || '未命名规则'}</strong>
          </div>
          <dl>
            {appliedSiteProfile.domain && (
              <>
                <dt>域名</dt>
                <dd>{appliedSiteProfile.domain}</dd>
              </>
            )}
            <dt>来源</dt>
            <dd>{formatSiteProfileSource(appliedSiteProfile.source)}</dd>
          </dl>
        </div>
      )}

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
        <div>
          <span>访问页面</span>
          <strong>{pagesVisited}</strong>
        </div>
        <div>
          <span>来源治理</span>
          <strong>{formatSourceGovernance(diagnostics.source_governance)}</strong>
        </div>
      </div>

      {assetCatalog?.enabled && (
        <div className="crawler-asset-catalog-summary">
          <div className="crawler-asset-catalog-header">
            <span>通用资产登记</span>
            <strong>{toFiniteNumber(assetCatalog.registered_count)} 项</strong>
          </div>
          <dl>
            <dt>采集资源关联</dt>
            <dd>{toFiniteNumber(assetCatalog.linked_count)} 项</dd>
            <dt>工作空间</dt>
            <dd>{assetCatalog.workspace_id || '统一资产池'}</dd>
          </dl>
        </div>
      )}

      {archiveMetadata?.attempted && (
        <div className="crawler-archive-metadata">
          <div>
            <span>公共媒体文件表</span>
            <strong>{toFiniteNumber(archiveMetadata.candidate_count)} 个候选</strong>
          </div>
          <dl>
            <dt>超限文件</dt>
            <dd>{toFiniteNumber(archiveMetadata.skipped_oversize_count)}</dd>
            <dt>解析状态</dt>
            <dd>{archiveMetadata.error ? '未完成' : '已完成'}</dd>
          </dl>
          {archiveMetadata.error && (
            <p className="crawler-diagnostics-note">{archiveMetadata.error}</p>
          )}
        </div>
      )}

      {resolverSummary && (
        <div className="crawler-resolver-diagnostics">
          <div className="crawler-resolver-diagnostics-header">
            <span>自动视频解析</span>
            <strong>{resolverSummary.provider}</strong>
          </div>
          <dl>
            <dt>传输协议</dt>
            <dd>{resolverSummary.protocol}</dd>
            <dt>选择格式</dt>
            <dd>{resolverSummary.format}</dd>
            <dt>音视频合并</dt>
            <dd>{resolverSummary.ffmpegUsed ? '已使用 FFmpeg' : '无需合并'}</dd>
          </dl>
        </div>
      )}

      {browserProbe && browserProbe.status !== 'not_used' && (
        <div className="crawler-browser-probe">
          <div className="crawler-browser-probe-header">
            <span>浏览器候选证据</span>
            <strong>{BROWSER_PROBE_STATUS_LABELS[browserProbe.status] || browserProbe.status}</strong>
          </div>

          <div className="crawler-browser-probe-grid">
            <div>
              <span>DOM 候选</span>
              <strong>{toFiniteNumber(browserProbe.dom_candidate_count)}</strong>
            </div>
            <div>
              <span>响应嗅探</span>
              <strong>{toFiniteNumber(browserProbe.sniffed_media_count)}</strong>
            </div>
            <div>
              <span>资源命中</span>
              <strong>{toFiniteNumber(browserProbe.resource_candidate_count)}</strong>
            </div>
            <div>
              <span>总候选</span>
              <strong>{toFiniteNumber(browserProbe.candidate_count)}</strong>
            </div>
          </div>

          {browserProbePreview.length > 0 && (
            <div className="crawler-browser-probe-preview">
              {browserProbePreview.map((candidate) => (
                <div key={`${candidate.source || 'unknown'}:${candidate.url}`}>
                  <span>{BROWSER_PROBE_SOURCE_LABELS[candidate.source] || candidate.source || '未知来源'}</span>
                  <code>{candidate.url}</code>
                </div>
              ))}
            </div>
          )}

          {browserProbe.message && (
            <p className="crawler-diagnostics-note">{browserProbe.message}</p>
          )}
        </div>
      )}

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
