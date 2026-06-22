import { useState, useEffect, useRef, useCallback } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import { apiService } from '../services/api';
import CrawlerForm from './CrawlerForm';
import CrawlerDiagnosticsPanel from './CrawlerDiagnosticsPanel';
import CrawlerJobList from './CrawlerJobList';
import AssetGallery from './AssetGallery';
import { useWorkflowTargetFocus } from '../hooks/useWorkflowTargetFocus';
import { queryAnimationTargets } from '../utils/animationTargets';
import { buildCrawlerResolverOptions } from '../utils/crawlerResolverOptions';
import './CrawlerTab.css';

function buildCrawlDiagnostics(response) {
  if (!response?.diagnostics) return null;
  return {
    ...response.diagnostics,
    assets: response?.assets || [],
    manifest_path: response?.manifest_path,
    asset_catalog: response?.asset_catalog || response?.diagnostics?.asset_catalog || null
  };
}

function formatAssetCatalogSummary(response) {
  const assetCatalog = response?.asset_catalog;
  if (!assetCatalog?.enabled) return '';
  const registeredCount = Number(assetCatalog.registered_count || 0);
  const destination = assetCatalog.workspace_id
    ? '并关联所选工作空间'
    : '并保留在统一资产池';
  return `通用资产目录登记 ${registeredCount} 项，${destination}。`;
}

function parseCrawlUrls(value) {
  return String(value || '')
    .split(/[\n,]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function parseDomSelectors(value) {
  const selectors = String(value || '')
    .split(/[\n,]+/)
    .map((item) => item.trim())
    .filter(Boolean);
  return selectors.length > 0 ? selectors : undefined;
}

function buildSiteProfileId(targetUrl) {
  try {
    const host = new URL(targetUrl).hostname || 'site';
    return host.replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 48) || 'site';
  } catch {
    return 'site';
  }
}

function countMediaFilterEntries(mediaFilters) {
  if (!mediaFilters) return 0;
  return Object.values(mediaFilters).reduce(
    (sum, value) => sum + (Array.isArray(value) ? value.length : 0),
    0
  );
}

/**
 * 即时数据爬取与离线批量自动标注 Container 主组件
 * 遵循 SOLID 规范之单一职责原则，将原本大文件拆解，专注于轮询状态更新、数据通信和视图拼装
 */
export default function CrawlerTab({
  images = [],
  onImagesLoaded,
  onImageSelected,
  refreshImagesTrigger,
  onVideoSelected,
  showToast,
  showAlert,
  showConfirm
}) {
  const containerRef = useRef(null);
  const [url, setUrl] = useState('');
  const [loading, setLoading] = useState(false);
  const [crawlDiagnostics, setCrawlDiagnostics] = useState(null);
  const [crawlBrowserFallbackEnabled, setCrawlBrowserFallbackEnabled] = useState(false);
  const [crawlBrowserScrollSteps, setCrawlBrowserScrollSteps] = useState(3);
  const [crawlBrowserAutoInteract, setCrawlBrowserAutoInteract] = useState(true);
  const [crawlBrowserSniffEnabled, setCrawlBrowserSniffEnabled] = useState(true);
  const [crawlResolverEnabled, setCrawlResolverEnabled] = useState(true);
  const [crawlResolverQuality, setCrawlResolverQuality] = useState('balanced');
  const [crawlResolverMaxHeight, setCrawlResolverMaxHeight] = useState(1080);
  const [crawlResolverAllowSeparateAv, setCrawlResolverAllowSeparateAv] = useState(true);
  const [crawlPaginationEnabled, setCrawlPaginationEnabled] = useState(false);
  const [crawlPaginationMaxPages, setCrawlPaginationMaxPages] = useState(3);
  const [crawlDomSelectorsText, setCrawlDomSelectorsText] = useState('');
  const [crawlerProfiles, setCrawlerProfiles] = useState([]);
  const [crawlerSiteProfiles, setCrawlerSiteProfiles] = useState([]);
  const [crawlSiteProfile, setCrawlSiteProfile] = useState('');
  const [crawlerCredentialProfiles, setCrawlerCredentialProfiles] = useState([]);
  const [crawlCredentialProfile, setCrawlCredentialProfile] = useState('');
  const [crawlerSessionProfiles, setCrawlerSessionProfiles] = useState([]);
  const [crawlSessionProfile, setCrawlSessionProfile] = useState('');
  const [assetWorkspaces, setAssetWorkspaces] = useState([]);
  const [crawlWorkspaceId, setCrawlWorkspaceId] = useState('');
  const [crawlAuthorizationStatus, setCrawlAuthorizationStatus] = useState('unknown');
  const [crawlIntendedUse, setCrawlIntendedUse] = useState('training_dataset');
  const [crawlTermsUrl, setCrawlTermsUrl] = useState('');
  const [crawlGovernanceNotes, setCrawlGovernanceNotes] = useState('');
  const [crawlPreflight, setCrawlPreflight] = useState(null);
  const [preflightLoading, setPreflightLoading] = useState(false);
  const [crawlMediaFilters, setCrawlMediaFilters] = useState(null);
  const [crawlJobs, setCrawlJobs] = useState([]);
  const [crawlJobStatusFilter, setCrawlJobStatusFilter] = useState('');
  const [selectedCrawlJob, setSelectedCrawlJob] = useState(null);
  const [crawlJobDetailLoading, setCrawlJobDetailLoading] = useState(false);
  const [queueWorkerStatus, setQueueWorkerStatus] = useState(null);
  const [queueWorkerLoading, setQueueWorkerLoading] = useState(false);
  const [crawlBatchUrls, setCrawlBatchUrls] = useState('');
  const [crawlMode, setCrawlMode] = useState('image'); // image, video
  const [videos, setVideos] = useState([]);
  const [uploadLoading, setUploadLoading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(null);
  const [workspaceView, setWorkspaceView] = useState('setup');

  const [imgSubTab, setImgSubTab] = useState('library'); // library, trash
  const [actionLoading, setActionLoading] = useState(false);

  // 伪标签自动标注状态
  const [prelabelTaskType, setPrelabelTaskType] = useState('detection'); // detection, classification
  const [prelabelModelSource, setPrelabelModelSource] = useState('onnx'); // onnx, pytorch, api
  const [prelabelModelPath, setPrelabelModelPath] = useState('');
  const [prelabelBackbone, setPrelabelBackbone] = useState('resnet50');
  const [prelabelApiProvider, setPrelabelApiProvider] = useState('openai');
  const [prelabelConfidence, setPrelabelConfidence] = useState(0.25);
  const [models, setModels] = useState([]);
  const [prelabelStatus, setPrelabelStatus] = useState(null);
  const [prelabelLoading, setPrelabelLoading] = useState(false);
  const [apiProvidersConfig, setApiProvidersConfig] = useState({
    openai: true,
    claude: true,
    domestic: true
  });

  // 一键式数据集生成流水线状态
  const [pipelineMode, setPipelineMode] = useState(false);
  const [pipelineExportFormat, setPipelineExportFormat] = useState('coco');
  const [pipelinePrelabelType, setPipelinePrelabelType] = useState('none');
  const [pipelinePrelabelPrompt, setPipelinePrelabelPrompt] = useState('');
  const [pipelinePrelabelQuestion, setPipelinePrelabelQuestion] = useState('');
  const [pipelineDagNodes, setPipelineDagNodes] = useState([
    { id: 'node_dehaze', type: 'dehazing', label: '图像去雾 (Dehaze)', enabled: false, params: {} },
    { id: 'node_super_res', type: 'super_resolution', label: '超分辨率 (SuperRes)', enabled: false, params: {} },
    { id: 'node_resize', type: 'resize', label: '等比缩放 (Resize)', enabled: false, params: { width: 640, height: 640 } }
  ]);
  const [pipelineTaskId, setPipelineTaskId] = useState(null);
  const [pipelineStatus, setPipelineStatus] = useState(null);
  const [pipelineLoading, setPipelineLoading] = useState(false);
  const [pipelineTestResult, setPipelineTestResult] = useState(null);
  const [pipelineTestLoading, setPipelineTestLoading] = useState(false);
  const [pipelineTestImage, setPipelineTestImage] = useState(null);
  const pipelineIntervalRef = useRef(null);

  const loadImages = useCallback(async () => {
    try {
      const data = await apiService.getImages();
      if (onImagesLoaded) {
        onImagesLoaded(data);
      }
    } catch (err) {
      console.error(err);
    }
  }, [onImagesLoaded]);

  const loadVideos = useCallback(async () => {
    try {
      const data = await apiService.getVideos();
      setVideos(data);
    } catch (err) {
      console.error(err);
    }
  }, []);

  const loadModels = useCallback(async () => {
    try {
      const data = await apiService.getModels();
      setModels(data);
      if (data.length > 0) {
        setPrelabelModelPath(data[0].local_path);
      }
    } catch (err) {
      console.error("鍔犺浇妯″瀷鍒楄〃澶辫触:", err);
      showToast("加载预训练模型权重失败", "error");
    }
  }, [showToast]);

  const loadApiConfig = useCallback(async () => {
    try {
      const settings = await apiService.getApiSettings();
      setApiProvidersConfig({
        openai: !!settings?.openai?.api_key,
        claude: !!settings?.claude?.api_key,
        domestic: !!settings?.domestic?.api_key
      });
    } catch (err) {
      console.error("鍔犺浇 API 閰嶇疆澶辫触:", err);
    }
  }, []);

  const loadCrawlerSettings = useCallback(async () => {
    try {
      const [profiles, siteProfiles, credentialProfiles, sessionProfiles] = await Promise.all([
        apiService.getCrawlerProfiles(),
        apiService.getCrawlerSiteProfiles({ include_disabled: true }),
        apiService.getCrawlerCredentialProfiles(),
        apiService.getCrawlerSessions()
      ]);
      setCrawlerProfiles(Array.isArray(profiles) ? profiles : profiles?.profiles || []);
      setCrawlerSiteProfiles(Array.isArray(siteProfiles) ? siteProfiles : siteProfiles?.profiles || []);
      setCrawlerCredentialProfiles(Array.isArray(credentialProfiles) ? credentialProfiles : credentialProfiles?.profiles || []);
      setCrawlerSessionProfiles(Array.isArray(sessionProfiles) ? sessionProfiles : sessionProfiles?.profiles || []);
    } catch (err) {
      console.error("鍔犺浇鐖櫕閰嶇疆澶辫触:", err);
    }
  }, []);

  const refreshCrawlerSessions = useCallback(async () => {
    try {
      const sessionProfiles = await apiService.getCrawlerSessions();
      setCrawlerSessionProfiles(Array.isArray(sessionProfiles) ? sessionProfiles : sessionProfiles?.profiles || []);
    } catch (err) {
      console.error("鍒锋柊鐖櫕浼氳瘽澶辫触:", err);
    }
  }, []);

  const loadAssetWorkspaces = useCallback(async () => {
    try {
      const response = await apiService.getAssetWorkspaces({ status: 'active' });
      const items = Array.isArray(response) ? response : response?.items || [];
      setAssetWorkspaces(items);
      setCrawlWorkspaceId((previous) => (
        items.some((workspace) => workspace.workspace_id === previous)
          ? previous
          : ''
      ));
    } catch (err) {
      console.error('加载采集数据工作空间失败:', err);
    }
  }, []);

  const loadCrawlJobs = useCallback(async () => {
    try {
      const jobs = await apiService.getCrawlJobs({ limit: 12, status: crawlJobStatusFilter || undefined });
      setCrawlJobs(Array.isArray(jobs) ? jobs : jobs?.jobs || []);
    } catch (err) {
      console.error("鍔犺浇閲囬泦浠诲姟澶辫触:", err);
    }
  }, [crawlJobStatusFilter]);

  const loadQueueWorkerStatus = useCallback(async () => {
    try {
      setQueueWorkerStatus(await apiService.getCrawlerQueueWorkerStatus());
    } catch (err) {
      console.error("鍔犺浇閲囬泦闃熷垪 worker 鐘舵€佸け璐?", err);
    }
  }, []);

  // 单图大模型打标预览测试
  const buildCrawlOptions = useCallback(() => ({
    workspace_id: crawlWorkspaceId || undefined,
    site_profile: crawlSiteProfile || undefined,
    credential_profile: crawlCredentialProfile || undefined,
    session_profile: crawlSessionProfile || undefined,
    browser_fallback: {
      enabled: crawlBrowserFallbackEnabled,
      scroll_steps: crawlBrowserScrollSteps,
      auto_interact: crawlBrowserAutoInteract,
      response_sniff_enabled: crawlBrowserSniffEnabled
    },
    resolver_options: crawlMode === 'video'
      ? buildCrawlerResolverOptions({
        enabled: crawlResolverEnabled,
        quality: crawlResolverQuality,
        maxHeight: crawlResolverMaxHeight,
        allowSeparateAv: crawlResolverAllowSeparateAv
      })
      : undefined,
    pagination: {
      enabled: crawlPaginationEnabled,
      max_pages: crawlPaginationMaxPages
    },
    dom_selectors: parseDomSelectors(crawlDomSelectorsText),
    media_filters: crawlMediaFilters || undefined,
    source_governance: {
      authorization_status: crawlAuthorizationStatus,
      intended_use: crawlIntendedUse,
      terms_url: crawlTermsUrl || undefined,
      notes: crawlGovernanceNotes || undefined
    }
  }), [
    crawlAuthorizationStatus,
    crawlBrowserAutoInteract,
    crawlBrowserFallbackEnabled,
    crawlBrowserScrollSteps,
    crawlBrowserSniffEnabled,
    crawlCredentialProfile,
    crawlDomSelectorsText,
    crawlGovernanceNotes,
    crawlIntendedUse,
    crawlMediaFilters,
    crawlPaginationEnabled,
    crawlPaginationMaxPages,
    crawlResolverAllowSeparateAv,
    crawlResolverEnabled,
    crawlResolverMaxHeight,
    crawlResolverQuality,
    crawlMode,
    crawlSessionProfile,
    crawlSiteProfile,
    crawlTermsUrl,
    crawlWorkspaceId
  ]);

  const applyCrawlerSiteProfile = useCallback((profileId) => {
    const profile = crawlerProfiles.find((profile) => profile.id === profileId);
    if (!profile) return;
    setCrawlBrowserFallbackEnabled(!!profile.browser_fallback?.enabled);
    setCrawlBrowserScrollSteps(Number(profile.browser_fallback?.scroll_steps || 3));
    setCrawlBrowserAutoInteract(profile.browser_fallback?.auto_interact !== false);
    setCrawlBrowserSniffEnabled(profile.browser_fallback?.response_sniff_enabled !== false);
    setCrawlPaginationEnabled(!!profile.pagination?.enabled);
    setCrawlPaginationMaxPages(Number(profile.pagination?.max_pages || 3));
    setCrawlMediaFilters(profile.media_filters || null);
    setCrawlDomSelectorsText((profile.dom_selectors || []).join('\n'));
  }, [crawlerProfiles]);

  useEffect(() => {
    if (crawlSiteProfile) {
      applyCrawlerSiteProfile(crawlSiteProfile);
    }
  }, [applyCrawlerSiteProfile, crawlSiteProfile]);

  const handlePreflight = useCallback(async () => {
    if (!url) return;
    setPreflightLoading(true);
    try {
      const result = await apiService.preflightCrawl(url, {
        ...buildCrawlOptions(),
        media_type: crawlMode
      });
      setCrawlPreflight(result);
      showToast('站点预检完成', 'success');
    } catch (err) {
      showToast(`站点预检失败: ${err.message}`, 'error');
    } finally {
      setPreflightLoading(false);
    }
  }, [buildCrawlOptions, crawlMode, showToast, url]);

  const applyPreflightRecommendation = useCallback(() => {
    const options = crawlPreflight?.recommended_options || {};
    if (options.browser_fallback) {
      setCrawlBrowserFallbackEnabled(!!options.browser_fallback.enabled);
      if (options.browser_fallback.scroll_steps !== undefined) {
        setCrawlBrowserScrollSteps(Number(options.browser_fallback.scroll_steps));
      }
      if (options.browser_fallback.auto_interact !== undefined) {
        setCrawlBrowserAutoInteract(!!options.browser_fallback.auto_interact);
      }
      if (options.browser_fallback.response_sniff_enabled !== undefined) {
        setCrawlBrowserSniffEnabled(!!options.browser_fallback.response_sniff_enabled);
      }
    }
    if (options.pagination) {
      setCrawlPaginationEnabled(!!options.pagination.enabled);
      if (options.pagination.max_pages !== undefined) {
        setCrawlPaginationMaxPages(Number(options.pagination.max_pages));
      }
    }
    setCrawlMediaFilters(options.media_filters);
    setCrawlDomSelectorsText((options.dom_selectors || []).join('\n'));
    showToast('已应用预检建议参数', 'success');
  }, [crawlPreflight, showToast]);

  const savePreflightAsSiteProfile = useCallback(async () => {
    if (!url || !crawlPreflight?.recommended_options) return;
    const profileId = buildSiteProfileId(url);
    const options = crawlPreflight.recommended_options;
    try {
      const sourceUrl = new URL(url);
      const candidatePreview = crawlPreflight?.candidates?.[crawlMode] || [];
      const saved = await apiService.saveCrawlerSiteProfile({
        id: profileId,
        label: sourceUrl.hostname || profileId,
        description: 'Saved from crawler preflight.',
        domain: sourceUrl.hostname,
        source_page_url: url,
        preflight_summary: {
          status: crawlPreflight.status || null,
          media_type: crawlMode,
          candidate_count: candidatePreview.length,
          dom_selector_count: (options.dom_selectors || []).length,
          media_filter_count: countMediaFilterEntries(options.media_filters)
        },
        browser_fallback: options.browser_fallback || null,
        pagination: options.pagination || null,
        media_filters: options.media_filters || null,
        dom_selectors: options.dom_selectors || null
      });
      await loadCrawlerSettings();
      setCrawlSiteProfile(saved.id || profileId);
      showToast('站点策略已保存', 'success');
    } catch (err) {
      showToast(`保存站点策略失败: ${err.message}`, 'error');
    }
  }, [crawlMode, crawlPreflight, loadCrawlerSettings, showToast, url]);

  const handleToggleCrawlerSiteProfile = useCallback(async (profile) => {
    if (!profile?.id) return;
    const nextEnabled = profile.enabled === false;
    try {
      await apiService.updateCrawlerSiteProfile(profile.id, { enabled: nextEnabled });
      if (!nextEnabled && crawlSiteProfile === profile.id) {
        setCrawlSiteProfile('');
      }
      await loadCrawlerSettings();
      showToast(nextEnabled ? '站点规则已启用' : '站点规则已停用', 'success');
    } catch (err) {
      showToast(`更新站点规则失败: ${err.message}`, 'error');
    }
  }, [crawlSiteProfile, loadCrawlerSettings, showToast]);

  const handleDeleteCrawlerSiteProfile = useCallback((profile) => {
    if (!profile?.id) return;
    showConfirm(
      '删除站点规则',
      `确定删除「${profile.label || profile.id}」吗？删除后同域自动适配将不再使用这条规则。`,
      async () => {
        try {
          await apiService.deleteCrawlerSiteProfile(profile.id);
          if (crawlSiteProfile === profile.id) {
            setCrawlSiteProfile('');
          }
          await loadCrawlerSettings();
          showToast('站点规则已删除', 'success');
        } catch (err) {
          showToast(`删除站点规则失败: ${err.message}`, 'error');
        }
      }
    );
  }, [crawlSiteProfile, loadCrawlerSettings, showConfirm, showToast]);

  const handleCreateCrawlBatch = useCallback(async () => {
    const urls = parseCrawlUrls(crawlBatchUrls);
    if (urls.length === 0) {
      showToast('请先填写至少一个 URL', 'warning');
      return;
    }
    setLoading(true);
    try {
      const result = await apiService.createCrawlBatch({
        urls,
        media_type: crawlMode,
        ...buildCrawlOptions()
      });
      showToast(`已加入采集队列: ${result.queued_count || urls.length}`, 'success');
      setCrawlBatchUrls('');
      await loadCrawlJobs();
    } catch (err) {
      showToast(`创建批量任务失败: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [buildCrawlOptions, crawlBatchUrls, crawlMode, loadCrawlJobs, showToast]);

  const handleDiscoverCrawlLinks = useCallback(async () => {
    if (!url) return;
    setLoading(true);
    try {
      const result = await apiService.discoverCrawlLinks({
        url,
        media_type: crawlMode,
        ...buildCrawlOptions()
      });
      showToast(`已发现并入队 ${result.queued_count || 0} 个链接`, 'success');
      await loadCrawlJobs();
    } catch (err) {
      showToast(`发现同站链接失败: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [buildCrawlOptions, crawlMode, loadCrawlJobs, showToast, url]);

  const restoreCrawlJobOptions = useCallback(async (jobId) => {
    try {
      const retryRequest = await apiService.getCrawlJobRetryRequest(jobId);
      const options = retryRequest.crawl_options || retryRequest.options || {};
      setUrl(retryRequest.url || '');
      setCrawlMode(retryRequest.media_type === 'video' ? 'video' : 'image');
      setCrawlSiteProfile(options.site_profile || '');
      setCrawlCredentialProfile(options.credential_profile || '');
      setCrawlSessionProfile(options.session_profile || '');
      setCrawlWorkspaceId(options.workspace_id || '');
      setCrawlBrowserFallbackEnabled(!!options.browser_fallback?.enabled);
      setCrawlBrowserScrollSteps(Number(options.browser_fallback?.scroll_steps || 3));
      setCrawlBrowserAutoInteract(options.browser_fallback?.auto_interact !== false);
      setCrawlBrowserSniffEnabled(options.browser_fallback?.response_sniff_enabled !== false);
      setCrawlResolverEnabled(options.resolver_options?.mode !== 'off');
      setCrawlResolverQuality(options.resolver_options?.quality || 'balanced');
      setCrawlResolverMaxHeight(Number(options.resolver_options?.max_height || 1080));
      setCrawlResolverAllowSeparateAv(options.resolver_options?.allow_separate_av !== false);
      setCrawlPaginationEnabled(!!options.pagination?.enabled);
      setCrawlPaginationMaxPages(Number(options.pagination?.max_pages || 3));
      setCrawlMediaFilters(options.media_filters || null);
      setCrawlDomSelectorsText((options.dom_selectors || []).join('\n'));
      setCrawlAuthorizationStatus(options.source_governance?.authorization_status || 'unknown');
      setCrawlIntendedUse(options.source_governance?.intended_use || 'training_dataset');
      setCrawlTermsUrl(options.source_governance?.terms_url || '');
      setCrawlGovernanceNotes(options.source_governance?.notes || '');
      setSelectedCrawlJob(null);
      showToast('已恢复任务参数', 'success');
    } catch (err) {
      showToast(`恢复任务参数失败: ${err.message}`, 'error');
    }
  }, [showToast]);

  const handleOpenCrawlJobDetail = useCallback(async (job) => {
    const jobId = job?.job_id || job;
    if (!jobId) return;
    setCrawlJobDetailLoading(true);
    try {
      setSelectedCrawlJob(
        await apiService.getCrawlJob(jobId, { include_retry: true })
      );
    } catch (err) {
      showToast(`加载采集任务详情失败: ${err.message}`, 'error');
    } finally {
      setCrawlJobDetailLoading(false);
    }
  }, [showToast]);

  const handleCloseCrawlJobDetail = useCallback(() => {
    setSelectedCrawlJob(null);
  }, []);

  const handleRetryCrawlJob = useCallback(async (job) => {
    const jobId = job?.job_id || job;
    if (!jobId) return;
    setLoading(true);
    try {
      await apiService.retryCrawlJob(jobId);
      setSelectedCrawlJob(null);
      showToast('采集任务已重新加入队列', 'success');
      await loadCrawlJobs();
    } catch (err) {
      showToast(`重新入队失败: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [loadCrawlJobs, showToast]);

  const handleRetryCrawlJobs = useCallback(async (jobIds) => {
    if (!Array.isArray(jobIds) || jobIds.length === 0) return false;
    setLoading(true);
    try {
      const result = await apiService.retryCrawlJobs(jobIds);
      showToast(`已将 ${result.retried_count || jobIds.length} 个采集任务重新加入队列`, 'success');
      await loadCrawlJobs();
      return true;
    } catch (err) {
      showToast(`批量重新入队失败: ${err.message}`, 'error');
      return false;
    } finally {
      setLoading(false);
    }
  }, [loadCrawlJobs, showToast]);

  const handleExecuteCrawlJob = useCallback(async (job) => {
    const jobId = job?.job_id || job;
    if (!jobId) return;
    setLoading(true);
    try {
      await apiService.executeCrawlJob(jobId);
      showToast('采集任务已执行', 'success');
      await loadCrawlJobs();
      if (crawlMode === 'image') await loadImages();
      if (crawlMode === 'video') await loadVideos();
    } catch (err) {
      showToast(`执行采集任务失败: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [crawlMode, loadCrawlJobs, loadImages, loadVideos, showToast]);

  const handleCancelCrawlJob = useCallback(async (job) => {
    const jobId = job?.job_id || job;
    if (!jobId) return;
    setLoading(true);
    try {
      await apiService.cancelCrawlJob(jobId);
      showToast('采集任务已取消', 'success');
      await loadCrawlJobs();
    } catch (err) {
      showToast(`取消采集任务失败: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [loadCrawlJobs, showToast]);

  const handleExecuteNextCrawlJob = useCallback(async () => {
    setQueueWorkerLoading(true);
    try {
      await apiService.executeNextCrawlJob();
      await loadCrawlJobs();
      await loadQueueWorkerStatus();
      showToast('下一条采集任务已执行', 'success');
    } catch (err) {
      showToast(`执行下一条任务失败: ${err.message}`, 'error');
    } finally {
      setQueueWorkerLoading(false);
    }
  }, [loadCrawlJobs, loadQueueWorkerStatus, showToast]);

  const handleExecuteQueuedCrawlJobs = useCallback(async () => {
    setQueueWorkerLoading(true);
    try {
      await apiService.executeQueuedCrawlJobs();
      await loadCrawlJobs();
      await loadQueueWorkerStatus();
      showToast('采集队列已执行', 'success');
    } catch (err) {
      showToast(`执行采集队列失败: ${err.message}`, 'error');
    } finally {
      setQueueWorkerLoading(false);
    }
  }, [loadCrawlJobs, loadQueueWorkerStatus, showToast]);

  const handleStartCrawlerQueueWorker = useCallback(async () => {
    setQueueWorkerLoading(true);
    try {
      await apiService.startCrawlerQueueWorker();
      await loadQueueWorkerStatus();
      showToast('后台采集队列已启动', 'success');
    } catch (err) {
      showToast(`启动后台队列失败: ${err.message}`, 'error');
    } finally {
      setQueueWorkerLoading(false);
    }
  }, [loadQueueWorkerStatus, showToast]);

  const handleStopCrawlerQueueWorker = useCallback(async () => {
    setQueueWorkerLoading(true);
    try {
      await apiService.stopCrawlerQueueWorker();
      await loadQueueWorkerStatus();
      showToast('后台采集队列已停止', 'success');
    } catch (err) {
      showToast(`停止后台队列失败: ${err.message}`, 'error');
    } finally {
      setQueueWorkerLoading(false);
    }
  }, [loadQueueWorkerStatus, showToast]);

  const handleTestPrelabel = async () => {
    const targetImage = pipelineTestImage || activeImages[0];
    if (!targetImage) {
      showToast("图库中目前没有任何图片样本，请先采集或导入图片！", "warning");
      return;
    }

    if (pipelinePrelabelType === 'none') {
      showToast("请先选择云端 AI 预打标的标注类型，不能为‘无’", "warning");
      return;
    }

    setPipelineTestLoading(true);
    setPipelineTestResult(null);
    showToast(`正在对样本图片 [${targetImage.filename || targetImage.id}] 运行 AI 打标测试...`, "info");

    const payload = {
      image_id: targetImage.id,
      task_type: pipelinePrelabelType,
      prompt: pipelinePrelabelPrompt || undefined,
      question: pipelinePrelabelQuestion || undefined
    };

    try {
      const res = await apiService.testPrelabel(payload);
      if (res.status === 'success') {
        setPipelineTestResult(res);
        showToast("单图 AI 预打标测试成功，结果已生成预览！", "success");
      } else {
        throw new Error(res.message || "请求未成功");
      }
    } catch (err) {
      showToast(`大模型打标测试失败: ${err.message}`, "error");
    } finally {
      setPipelineTestLoading(false);
    }
  };


  // 轮询一键流水线任务状态
  const pollPipelineStatus = useCallback((taskId) => {
    if (pipelineIntervalRef.current) {
      clearInterval(pipelineIntervalRef.current);
    }
    pipelineIntervalRef.current = setInterval(async () => {
      try {
        const status = await apiService.getIntegrationPipelineStatus(taskId);
        setPipelineStatus(status);
        if (status.status === 'completed' || status.status === 'failed') {
          clearInterval(pipelineIntervalRef.current);
          pipelineIntervalRef.current = null;
          setPipelineLoading(false);
          if (status.status === 'completed') {
            showToast("一键数据集生成流水线任务已全部完成！", "success");
            loadImages();
            loadVideos();
          } else {
            showToast(`流水线任务执行失败: ${status.message || '未知错误'}`, "error");
          }
        }
      } catch (err) {
        console.error("轮询流水线状态失败:", err);
        clearInterval(pipelineIntervalRef.current);
        pipelineIntervalRef.current = null;
        setPipelineLoading(false);
      }
    }, 1500);
  }, [loadImages, loadVideos, showToast]);

  // 组件卸载时清理定时器
  useEffect(() => {
    return () => {
      if (pipelineIntervalRef.current) {
        clearInterval(pipelineIntervalRef.current);
      }
    };
  }, []);

  // 启动一键数据集生成流水线
  const handleStartPipeline = async () => {
    if (!url) {
      showToast("请输入需要采集的网页 URL", "warning");
      return;
    }
    setPipelineLoading(true);
    setPipelineStatus({ status: 'processing', progress: 5, message: '正在创建并初始化流水线...' });

    // 按拓扑顺序组装启用的 DAG 预处理算子配置
    const activeNodes = pipelineDagNodes.filter(n => n.enabled);
    const pipelineConfigs = activeNodes.map((node, index) => {
      return {
        id: node.id,
        type: node.type,
        params: node.params,
        dependencies: index > 0 ? [activeNodes[index - 1].id] : []
      };
    });

    // 组装 prelabel_configs
    let prelabelConfigs = null;
    if (pipelinePrelabelType && pipelinePrelabelType !== 'none') {
      prelabelConfigs = {
        task_type: pipelinePrelabelType,
        prompt: pipelinePrelabelPrompt || undefined,
        question: pipelinePrelabelQuestion || undefined
      };
    }

    const payload = {
      url: url,
      media_type: crawlMode,
      pipeline_configs: pipelineConfigs.length > 0 ? pipelineConfigs : null,
      prelabel_configs: prelabelConfigs,
      export_format: (pipelineExportFormat && pipelineExportFormat !== 'none') ? pipelineExportFormat : null
    };

    try {
      const res = await apiService.runIntegrationPipeline(payload);
      if (res.status === 'success' && res.task_id) {
        setPipelineTaskId(res.task_id);
        showToast("一键数据集生成流水线已在后台成功排期启动", "info");
        pollPipelineStatus(res.task_id);
      } else {
        throw new Error(res.message || "未返回有效的任务ID");
      }
    } catch (err) {
      showToast(`启动流水线失败: ${err.message}`, "error");
      setPipelineLoading(false);
      setPipelineStatus(null);
    }
  };

  // 1. 卡片列表刷新、Tab切换时的交错 stagger 入场动画 (引入更高端的回弹机械感)
  useGSAP(() => {
    const targets = queryAnimationTargets(containerRef, ".image-card, .video-card");
    if (targets.length === 0) return;

    gsap.fromTo(targets,
      { opacity: 0, y: 22, scale: 0.92 },
      { opacity: 1, y: 0, scale: 1, stagger: 0.025, duration: 0.45, ease: "back.out(1.5)" }
    );
  }, { dependencies: [images, videos, imgSubTab, crawlMode], scope: containerRef });

  // 2. 批量标注启动后的动效
  useGSAP(() => {
    if (prelabelStatus && prelabelStatus.status === 'processing') {
      const targets = queryAnimationTargets(containerRef, ".tech-progress-bar, .crawler-progress-desc");
      if (targets.length === 0) return;

      gsap.from(targets, {
        opacity: 0,
        y: 5,
        stagger: 0.05,
        duration: 0.3
      });
    }
  }, { dependencies: [prelabelStatus?.status === 'processing'], scope: containerRef });

  const pollPrelabelStatus = useCallback(() => {
    const interval = setInterval(async () => {
      try {
        const status = await apiService.getAutoPrelabelStatus();
        setPrelabelStatus(status);
        if (status.status === 'completed' || status.status === 'failed') {
          clearInterval(interval);
          setPrelabelLoading(false);
          loadImages();
          if (status.status === 'completed') {
            showToast("批量离线预标注任务已全部完成！", "success");
          } else {
            showToast("批量离线预标注执行失败", "error");
          }
        }
      } catch (err) {
        console.error("轮询自动标注状态失败:", err);
        clearInterval(interval);
        setPrelabelLoading(false);
      }
    }, 1500);
    return interval;
  }, [loadImages, showToast]);

  useEffect(() => {
    loadModels();
    loadApiConfig();
  }, [loadModels, loadApiConfig]);

  useEffect(() => {
    loadCrawlerSettings();
    loadAssetWorkspaces();
    loadCrawlJobs();
    loadQueueWorkerStatus();
  }, [loadAssetWorkspaces, loadCrawlerSettings, loadCrawlJobs, loadQueueWorkerStatus]);

  useEffect(() => {
    let interval = null;
    const checkInitialStatus = async () => {
      try {
        const status = await apiService.getAutoPrelabelStatus();
        setPrelabelStatus(status);
        if (status.status === 'processing') {
          setPrelabelLoading(true);
          interval = pollPrelabelStatus();
        }
      } catch (err) {
        console.error(err);
      }
    };
    checkInitialStatus();
    return () => {
      if (interval) clearInterval(interval);
    };
  }, [pollPrelabelStatus]);

  const handleStartPrelabel = async () => {
    setPrelabelLoading(true);
    setPrelabelStatus({ status: 'processing', processed_images: 0, total_images: 0, message: '正在启动任务...' });
    try {
      const extraParams = {
        confidence_threshold: parseFloat(prelabelConfidence)
      };
      if (prelabelModelSource === 'onnx' || prelabelModelSource === 'pytorch') {
        extraParams.model_path = prelabelModelPath;
      }
      if (prelabelModelSource === 'pytorch') {
        extraParams.backbone = prelabelBackbone;
      }
      if (prelabelModelSource === 'api') {
        extraParams.api_provider = prelabelApiProvider;
      }

      await apiService.startAutoPrelabel(prelabelModelSource, prelabelTaskType, extraParams);
      showToast("批量预标注任务已在后台成功排期启动", "info");
      pollPrelabelStatus();
    } catch (err) {
      showToast(`启动自动标注任务失败: ${err.message}`, "error");
      setPrelabelLoading(false);
      setPrelabelStatus(null);
    }
  };

  const handleRestoreImage = async (e, id) => {
    e.stopPropagation();
    setActionLoading(true);
    try {
      await apiService.restoreImage(id);
      showToast("图片已从回收站还原并归档图库", "success");
      await loadImages();
    } catch (err) {
      showToast(`还原失败: ${err.message}`, "error");
    } finally {
      setActionLoading(false);
    }
  };

  const handleDeleteImage = async (e, id) => {
    e.stopPropagation();
    showConfirm("永久物理删除", "确定要永久物理删除这张图片及其磁盘文件吗？此操作不可逆，将直接销毁所有标注数据！", async () => {
      setActionLoading(true);
      try {
        await apiService.deleteImage(id);
        showToast("已物理清除磁盘图片及标注关联", "success");
        await loadImages();
      } catch (err) {
        showToast(`删除失败: ${err.message}`, "error");
      } finally {
        setActionLoading(false);
      }
    });
  };

  useEffect(() => {
    if (crawlMode === 'image') {
      loadImages();
    } else {
      loadVideos();
    }
  }, [refreshImagesTrigger, crawlMode, loadImages, loadVideos]);

  const handleCrawl = async (e) => {
    e.preventDefault();
    if (!url) return;
    setLoading(true);
    setCrawlDiagnostics(null);
    const crawlOptions = buildCrawlOptions();
    showToast(crawlMode === 'image' ? '正在采集网页图片资源，请稍候...' : '正在下载归档视频文件，请稍候...', 'info');

    try {
      if (crawlMode === 'image') {
        const res = await apiService.crawlImages(url, crawlOptions);
        setCrawlDiagnostics(buildCrawlDiagnostics(res));
        showAlert(
          "采集任务完成",
          `爬取成功！共找到并下载了 ${res.crawled_count} 张图片，其中导入数据库 ${res.imported_count} 张。${formatAssetCatalogSummary(res)}`
        );
        loadImages();
      } else {
        const res = await apiService.crawlVideos(url, crawlOptions);
        setCrawlDiagnostics(buildCrawlDiagnostics(res));
        showAlert(
          "采集任务完成",
          `爬取成功！已自动嗅探、下载并保存了 ${res.crawled_count} 个高质量视频文件。${formatAssetCatalogSummary(res)}`
        );
        loadVideos();
      }
      setUrl('');
    } catch (err) {
      const diagnostics = err.diagnostics || err.detail?.diagnostics || null;
      setCrawlDiagnostics(diagnostics);
      showToast(`采集失败: ${err.message}`, "error");
    } finally {
      setLoading(false);
    }
  };

  const handleImageUpload = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;

    setUploadLoading(true);
    setUploadProgress(0);
    showToast("正在导入本地图像样本...", "info");

    try {
      const result = await apiService.uploadImage(file, setUploadProgress);
      showToast(`图像已导入图库：${result.filename}`, "success");
      await loadImages();
    } catch (err) {
      showToast(`图像导入失败: ${err.message}`, "error");
    } finally {
      setUploadLoading(false);
      setUploadProgress(null);
      event.target.value = "";
    }
  };

  const activeImages = images.filter(img => img.status !== 'discarded');
  const discardedImages = images.filter(img => img.status === 'discarded');
  useWorkflowTargetFocus('crawler', `${crawlJobs.length}-${crawlJobStatusFilter}`);

  return (
    <div ref={containerRef} className="crawler-container">
      <div className="crawler-left-column">
        <div className="crawler-workspace-tabs" role="tablist" aria-label="采集工作区">
          <button
            type="button"
            role="tab"
            aria-selected={workspaceView === 'setup'}
            className={workspaceView === 'setup' ? 'is-active' : ''}
            onClick={() => setWorkspaceView('setup')}
          >
            采集设置
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={workspaceView === 'jobs'}
            className={workspaceView === 'jobs' ? 'is-active' : ''}
            onClick={() => setWorkspaceView('jobs')}
          >
            任务队列
            {crawlJobs.length > 0 && <span>{crawlJobs.length}</span>}
          </button>
        </div>

        <div className="crawler-workspace-content workspace-scroll-region">
          {workspaceView === 'setup' && (
            <>
              <CrawlerForm
                crawlMode={crawlMode}
                setCrawlMode={setCrawlMode}
                url={url}
                setUrl={setUrl}
                crawlBatchUrls={crawlBatchUrls}
                setCrawlBatchUrls={setCrawlBatchUrls}
                assetWorkspaces={assetWorkspaces}
                crawlWorkspaceId={crawlWorkspaceId}
                setCrawlWorkspaceId={setCrawlWorkspaceId}
                loading={loading}
                handleCrawl={handleCrawl}
                handleCreateCrawlBatch={handleCreateCrawlBatch}
                handleDiscoverCrawlLinks={handleDiscoverCrawlLinks}
                preflightLoading={preflightLoading}
                crawlPreflight={crawlPreflight}
                crawlDiagnostics={crawlDiagnostics}
                crawlMediaFilters={crawlMediaFilters}
                handlePreflight={handlePreflight}
                applyPreflightRecommendation={applyPreflightRecommendation}
                savePreflightAsSiteProfile={savePreflightAsSiteProfile}
                prelabelTaskType={prelabelTaskType}
                setPrelabelTaskType={setPrelabelTaskType}
                prelabelModelSource={prelabelModelSource}
                setPrelabelModelSource={setPrelabelModelSource}
                prelabelModelPath={prelabelModelPath}
                setPrelabelModelPath={setPrelabelModelPath}
                models={models}
                prelabelBackbone={prelabelBackbone}
                setPrelabelBackbone={setPrelabelBackbone}
                prelabelApiProvider={prelabelApiProvider}
                setPrelabelApiProvider={setPrelabelApiProvider}
                prelabelConfidence={prelabelConfidence}
                setPrelabelConfidence={setPrelabelConfidence}
                prelabelLoading={prelabelLoading}
                handleStartPrelabel={handleStartPrelabel}
                prelabelStatus={prelabelStatus}
                setPrelabelStatus={setPrelabelStatus}
                apiProvidersConfig={apiProvidersConfig}
                uploadLoading={uploadLoading}
                uploadProgress={uploadProgress}
                handleImageUpload={handleImageUpload}
                crawlBrowserFallbackEnabled={crawlBrowserFallbackEnabled}
                setCrawlBrowserFallbackEnabled={setCrawlBrowserFallbackEnabled}
                crawlBrowserScrollSteps={crawlBrowserScrollSteps}
                setCrawlBrowserScrollSteps={setCrawlBrowserScrollSteps}
                crawlBrowserAutoInteract={crawlBrowserAutoInteract}
                setCrawlBrowserAutoInteract={setCrawlBrowserAutoInteract}
                crawlBrowserSniffEnabled={crawlBrowserSniffEnabled}
                setCrawlBrowserSniffEnabled={setCrawlBrowserSniffEnabled}
                crawlResolverEnabled={crawlResolverEnabled}
                setCrawlResolverEnabled={setCrawlResolverEnabled}
                crawlResolverQuality={crawlResolverQuality}
                setCrawlResolverQuality={setCrawlResolverQuality}
                crawlResolverMaxHeight={crawlResolverMaxHeight}
                setCrawlResolverMaxHeight={setCrawlResolverMaxHeight}
                crawlResolverAllowSeparateAv={crawlResolverAllowSeparateAv}
                setCrawlResolverAllowSeparateAv={setCrawlResolverAllowSeparateAv}
                crawlPaginationEnabled={crawlPaginationEnabled}
                setCrawlPaginationEnabled={setCrawlPaginationEnabled}
                crawlPaginationMaxPages={crawlPaginationMaxPages}
                setCrawlPaginationMaxPages={setCrawlPaginationMaxPages}
                crawlDomSelectorsText={crawlDomSelectorsText}
                setCrawlDomSelectorsText={setCrawlDomSelectorsText}
                crawlerProfiles={crawlerProfiles}
                crawlerSiteProfiles={crawlerSiteProfiles}
                crawlSiteProfile={crawlSiteProfile}
                setCrawlSiteProfile={setCrawlSiteProfile}
                onToggleSiteProfile={handleToggleCrawlerSiteProfile}
                onDeleteSiteProfile={handleDeleteCrawlerSiteProfile}
                crawlerCredentialProfiles={crawlerCredentialProfiles}
                crawlCredentialProfile={crawlCredentialProfile}
                setCrawlCredentialProfile={setCrawlCredentialProfile}
                crawlerSessionProfiles={crawlerSessionProfiles}
                crawlSessionProfile={crawlSessionProfile}
                setCrawlSessionProfile={setCrawlSessionProfile}
                refreshCrawlerSessions={refreshCrawlerSessions}
                showToast={showToast}
                showConfirm={showConfirm}
                crawlAuthorizationStatus={crawlAuthorizationStatus}
                setCrawlAuthorizationStatus={setCrawlAuthorizationStatus}
                crawlIntendedUse={crawlIntendedUse}
                setCrawlIntendedUse={setCrawlIntendedUse}
                crawlTermsUrl={crawlTermsUrl}
                setCrawlTermsUrl={setCrawlTermsUrl}
                crawlGovernanceNotes={crawlGovernanceNotes}
                setCrawlGovernanceNotes={setCrawlGovernanceNotes}
                pipelineMode={pipelineMode}
                setPipelineMode={setPipelineMode}
                pipelineExportFormat={pipelineExportFormat}
                setPipelineExportFormat={setPipelineExportFormat}
                pipelinePrelabelType={pipelinePrelabelType}
                setPipelinePrelabelType={setPipelinePrelabelType}
                pipelinePrelabelPrompt={pipelinePrelabelPrompt}
                setPipelinePrelabelPrompt={setPipelinePrelabelPrompt}
                pipelinePrelabelQuestion={pipelinePrelabelQuestion}
                setPipelinePrelabelQuestion={setPipelinePrelabelQuestion}
                pipelineDagNodes={pipelineDagNodes}
                setPipelineDagNodes={setPipelineDagNodes}
                pipelineTaskId={pipelineTaskId}
                pipelineStatus={pipelineStatus}
                setPipelineStatus={setPipelineStatus}
                pipelineLoading={pipelineLoading}
                handleStartPipeline={handleStartPipeline}
                activeImages={activeImages}
                pipelineTestImage={pipelineTestImage}
                setPipelineTestImage={setPipelineTestImage}
                pipelineTestLoading={pipelineTestLoading}
                pipelineTestResult={pipelineTestResult}
                setPipelineTestResult={setPipelineTestResult}
                handleTestPrelabel={handleTestPrelabel}
              />
              <CrawlerDiagnosticsPanel diagnostics={crawlDiagnostics} />
            </>
          )}

          {workspaceView === 'jobs' && (
            <div data-workflow-section="crawl_jobs">
              <CrawlerJobList
                jobs={crawlJobs}
                loading={loading}
                queueWorkerStatus={queueWorkerStatus}
                queueWorkerLoading={queueWorkerLoading}
                statusFilter={crawlJobStatusFilter}
                onStatusFilterChange={setCrawlJobStatusFilter}
                selectedJob={selectedCrawlJob}
                detailLoading={crawlJobDetailLoading}
                onOpenJobDetail={handleOpenCrawlJobDetail}
                onCloseJobDetail={handleCloseCrawlJobDetail}
                onRefresh={loadCrawlJobs}
                onRestoreJob={restoreCrawlJobOptions}
                onRetryJob={handleRetryCrawlJob}
                onRetryJobs={handleRetryCrawlJobs}
                onExecuteJob={handleExecuteCrawlJob}
                onCancelJob={handleCancelCrawlJob}
                onExecuteNext={handleExecuteNextCrawlJob}
                onExecuteQueue={handleExecuteQueuedCrawlJobs}
                onStartWorker={handleStartCrawlerQueueWorker}
                onStopWorker={handleStopCrawlerQueueWorker}
              />
            </div>
          )}
        </div>
      </div>

      <AssetGallery
        crawlMode={crawlMode}
        imgSubTab={imgSubTab}
        setImgSubTab={setImgSubTab}
        activeImages={activeImages}
        discardedImages={discardedImages}
        videos={videos}
        loadImages={loadImages}
        loadVideos={loadVideos}
        onImageSelected={onImageSelected}
        onVideoSelected={onVideoSelected}
        handleRestoreImage={handleRestoreImage}
        handleDeleteImage={handleDeleteImage}
        actionLoading={actionLoading}
      />
    </div>
  );
}
