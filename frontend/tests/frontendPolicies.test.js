import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const readSource = (relativePath) =>
  readFile(new URL(`../${relativePath}`, import.meta.url), 'utf8');

test('application shell uses persistent collapsible side navigation and dark-only chrome', async () => {
  const [app, styles] = await Promise.all([
    readSource('src/App.jsx'),
    readSource('src/App.css')
  ]);

  assert.match(app, /const NAV_COLLAPSED_STORAGE_KEY = 'platform\.navigation\.collapsed';/);
  assert.match(app, /className={`app-shell \$\{navigationCollapsed \? 'is-collapsed' : 'is-expanded'\}`}/);
  assert.match(app, /className="app-sidebar"/);
  assert.match(app, /aria-label="主功能导航"/);
  assert.match(app, /aria-expanded={!navigationCollapsed}/);
  assert.match(app, /localStorage\.setItem\(NAV_COLLAPSED_STORAGE_KEY/);
  assert.doesNotMatch(app, /toggleTheme|LightThemeOverrides|<Sun|<Moon/);

  assert.match(styles, /\.app-shell\s*\{[^}]*grid-template-columns:\s*220px minmax\(0, 1fr\)/s);
  assert.match(styles, /\.app-shell\.is-collapsed\s*\{[^}]*grid-template-columns:\s*64px minmax\(0, 1fr\)/s);
  assert.match(styles, /@media screen and \(max-width: 1439px\)[\s\S]*?\.app-shell[\s\S]*?grid-template-columns:\s*64px minmax\(0, 1fr\)/);
  assert.match(styles, /@media screen and \(max-width: 900px\)[\s\S]*?\.app-sidebar[\s\S]*?position:\s*fixed/);
});

test('crawler workspace separates setup and task queue instead of stacking both in a narrow rail', async () => {
  const [crawler, styles] = await Promise.all([
    readSource('src/components/CrawlerTab.jsx'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(crawler, /const \[workspaceView, setWorkspaceView\] = useState\('setup'\);/);
  assert.match(crawler, /className="crawler-workspace-tabs"/);
  assert.match(crawler, /role="tablist"/);
  assert.match(crawler, /aria-selected={workspaceView === 'setup'}/);
  assert.match(crawler, /aria-selected={workspaceView === 'jobs'}/);
  assert.match(crawler, /workspaceView === 'setup'/);
  assert.match(crawler, /workspaceView === 'jobs'/);

  assert.match(styles, /\.crawler-container\s*\{[^}]*grid-template-columns:\s*minmax\(320px, 360px\) minmax\(0, 1fr\)/s);
  assert.match(styles, /\.crawler-workspace-tabs/);
  assert.match(styles, /\.crawler-job-summary-grid\s*\{[^}]*grid-template-columns:\s*repeat\(2, minmax\(0, 1fr\)\)/s);
  assert.doesNotMatch(styles, /border-left:\s*3px solid/);
});

test('crawler image library renders independent asset cards without overlap', async () => {
  const [gallery, styles] = await Promise.all([
    readSource('src/components/AssetGallery.jsx'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(gallery, /className="crawler-image-preview"/);
  assert.match(gallery, /className="crawler-image-meta"/);
  assert.match(gallery, /className={`crawler-image-state \$\{statusTone\}`}/);
  assert.doesNotMatch(gallery, /className={`image-badge/);
  assert.doesNotMatch(gallery, /onMouseMove=/);

  assert.match(styles, /\.crawler-container \.resource-grid\s*\{[^}]*grid-auto-rows:\s*max-content;/s);
  assert.match(styles, /\.crawler-container \.image-card\s*\{[^}]*grid-template-rows:\s*auto auto;[^}]*aspect-ratio:\s*auto;/s);
  assert.match(styles, /\.crawler-image-preview\s*\{[^}]*aspect-ratio:\s*4 \/ 3;/s);
  assert.match(styles, /\.crawler-container \.crawler-image-el\s*\{[^}]*object-fit:\s*contain;/s);
});

test('desktop workspaces use a single bounded scroll surface without page overflow', async () => {
  const styles = await readSource('src/App.css');

  assert.match(styles, /\.app-main\s*\{[^}]*min-height:\s*0;[^}]*overflow:\s*hidden;/s);
  assert.match(styles, /\.workspace-page\s*\{[^}]*min-height:\s*0;[^}]*overflow:\s*hidden;/s);
  assert.match(styles, /\.workspace-scroll-region\s*\{[^}]*overflow:\s*auto;/s);
  assert.match(styles, /body\s*\{[^}]*overflow:\s*hidden;/s);
});

test('model workspace uses a dedicated scroll container', async () => {
  const [component, styles] = await Promise.all([
    readSource('src/components/ModelTab.jsx'),
    readSource('src/components/ModelTab.css')
  ]);

  assert.match(component, /main-display-panel model-workspace-scroll/);
  assert.match(styles, /\.model-workspace-scroll\s*\{[^}]*overflow-y:\s*auto/s);
  assert.match(styles, /\.model-workspace-scroll \.drag-upload-zone\s*\{[^}]*flex:\s*0 0 auto/s);
});

test('API service routes requests through the timeout wrapper', async () => {
  const source = await readSource('src/services/api.js');

  assert.match(source, /globalThis\.fetch/);
  assert.match(source, /export const apiFetch = fetchWithTimeout;/);
  assert.match(source, /const fetch = apiFetch;/);
  assert.match(source, /buildRequestHeaders/);
});

test('crawler requests use a dedicated configurable timeout with a friendly error', async () => {
  const [runtimeConfig, apiService] = await Promise.all([
    readSource('src/config/runtime.js'),
    readSource('src/services/api.js')
  ]);

  assert.match(runtimeConfig, /DEFAULT_CRAWL_REQUEST_TIMEOUT_MS\s*=\s*600000/);
  assert.match(runtimeConfig, /VITE_CRAWL_REQUEST_TIMEOUT_MS/);
  assert.match(runtimeConfig, /crawlRequestTimeoutMs:/);
  assert.match(apiService, /timeoutMs\s*=\s*runtimeConfig\.apiRequestTimeoutMs/);
  assert.match(apiService, /timeoutError\.code\s*=\s*'REQUEST_TIMEOUT'/);
  assert.match(apiService, /采集请求超时，请减少分页或资源数量后重试/);
  assert.match(
    apiService,
    /async crawlImages\(url, crawlOptions = \{\}\)[\s\S]*?timeoutMs:\s*runtimeConfig\.crawlRequestTimeoutMs/
  );
  assert.match(
    apiService,
    /async crawlVideos\(url, crawlOptions = \{\}\)[\s\S]*?timeoutMs:\s*runtimeConfig\.crawlRequestTimeoutMs/
  );
});

test('crawler surfaces backend diagnostics to operators', async () => {
  const [apiService, crawlerTab, diagnosticsPanel, crawlerStyles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/CrawlerTab.jsx'),
    readSource('src/components/CrawlerDiagnosticsPanel.jsx'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(apiService, /createApiError/);
  assert.match(apiService, /error\.detail = detail/);
  assert.match(apiService, /error\.diagnostics = detail\.diagnostics/);
  assert.match(apiService, /throw await createApiError\(response, 'Crawl failed'\)/);
  assert.match(apiService, /throw await createApiError\(response, 'Crawl video failed'\)/);

  assert.match(crawlerTab, /const \[crawlDiagnostics, setCrawlDiagnostics\] = useState\(null\);/);
  assert.match(crawlerTab, /function buildCrawlDiagnostics\(response\)/);
  assert.match(crawlerTab, /assets:\s*response\?\.assets \|\| \[\]/);
  assert.match(crawlerTab, /manifest_path:\s*response\?\.manifest_path/);
  assert.match(crawlerTab, /setCrawlDiagnostics\(buildCrawlDiagnostics\(res\)\)/);
  assert.match(crawlerTab, /err\.diagnostics \|\| err\.detail\?\.diagnostics/);
  assert.match(crawlerTab, /<CrawlerDiagnosticsPanel diagnostics=\{crawlDiagnostics\} \/>/);

  assert.match(diagnosticsPanel, /crawler-diagnostics-panel/);
  assert.match(diagnosticsPanel, /robots_allowed/);
  assert.match(diagnosticsPanel, /browser_fallback_used/);
  assert.match(diagnosticsPanel, /browser_probe/);
  assert.match(diagnosticsPanel, /candidate_preview/);
  assert.match(diagnosticsPanel, /dom_candidate_count/);
  assert.match(diagnosticsPanel, /sniffed_media_count/);
  assert.match(diagnosticsPanel, /resource_candidate_count/);
  assert.match(diagnosticsPanel, /source_count/);
  assert.match(diagnosticsPanel, /source_url_preview/);
  assert.match(diagnosticsPanel, /duplicate_content_count/);
  assert.match(diagnosticsPanel, /内容重复/);
  assert.match(diagnosticsPanel, /pages_visited/);
  assert.match(diagnosticsPanel, /访问页面/);
  assert.match(diagnosticsPanel, /source_governance:\s*'来源授权检查'/);
  assert.match(diagnosticsPanel, /applied_site_profile/);
  assert.match(diagnosticsPanel, /自动应用站点规则/);
  assert.match(diagnosticsPanel, /diagnostics\.manifest_path/);
  assert.match(crawlerStyles, /\.crawler-diagnostics-panel/);
  assert.match(crawlerStyles, /\.crawler-diagnostics-grid/);
  assert.match(crawlerStyles, /\.crawler-applied-profile/);
  assert.match(crawlerStyles, /\.crawler-browser-probe/);
  assert.match(crawlerStyles, /\.crawler-browser-probe-preview/);
  assert.match(crawlerStyles, /\.crawler-manifest-path/);
});

test('crawler exposes request-level browser rendering options', async () => {
  const [apiService, crawlerTab, crawlerForm, crawlerStyles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/CrawlerTab.jsx'),
    readSource('src/components/CrawlerForm.jsx'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(apiService, /async crawlImages\(url, crawlOptions = \{\}\)/);
  assert.match(apiService, /async crawlVideos\(url, crawlOptions = \{\}\)/);
  assert.match(apiService, /async getCrawlerProfiles\(\)/);
  assert.match(apiService, /\/config\/crawler-profiles/);
  assert.match(apiService, /async getCrawlerCredentialProfiles\(\)/);
  assert.match(apiService, /\/config\/crawler-credential-profiles/);
  assert.match(apiService, /JSON\.stringify\(\{ url, \.\.\.crawlOptions \}\)/);

  assert.match(crawlerTab, /const \[crawlerProfiles, setCrawlerProfiles\] = useState\(\[\]\);/);
  assert.match(crawlerTab, /const \[crawlSiteProfile, setCrawlSiteProfile\] = useState\(''\);/);
  assert.match(crawlerTab, /const \[crawlerCredentialProfiles, setCrawlerCredentialProfiles\] = useState\(\[\]\);/);
  assert.match(crawlerTab, /const \[crawlCredentialProfile, setCrawlCredentialProfile\] = useState\(''\);/);
  assert.match(crawlerTab, /const \[crawlAuthorizationStatus, setCrawlAuthorizationStatus\] = useState\('unknown'\);/);
  assert.match(crawlerTab, /const \[crawlIntendedUse, setCrawlIntendedUse\] = useState\('training_dataset'\);/);
  assert.match(crawlerTab, /source_governance:\s*\{/);
  assert.match(crawlerTab, /authorization_status:\s*crawlAuthorizationStatus/);
  assert.match(crawlerTab, /intended_use:\s*crawlIntendedUse/);
  assert.match(crawlerTab, /apiService\.getCrawlerProfiles\(\)/);
  assert.match(crawlerTab, /const \[crawlBrowserFallbackEnabled, setCrawlBrowserFallbackEnabled\] = useState\(false\);/);
  assert.match(crawlerTab, /const \[crawlBrowserScrollSteps, setCrawlBrowserScrollSteps\] = useState\(3\);/);
  assert.match(crawlerTab, /const \[crawlPaginationEnabled, setCrawlPaginationEnabled\] = useState\(false\);/);
  assert.match(crawlerTab, /const \[crawlPaginationMaxPages, setCrawlPaginationMaxPages\] = useState\(3\);/);
  assert.match(crawlerTab, /browser_fallback:\s*\{/);
  assert.match(crawlerTab, /enabled:\s*crawlBrowserFallbackEnabled/);
  assert.match(crawlerTab, /scroll_steps:\s*crawlBrowserScrollSteps/);
  assert.match(crawlerTab, /pagination:\s*\{/);
  assert.match(crawlerTab, /enabled:\s*crawlPaginationEnabled/);
  assert.match(crawlerTab, /max_pages:\s*crawlPaginationMaxPages/);
  assert.match(crawlerTab, /site_profile:\s*crawlSiteProfile \|\| undefined/);
  assert.match(crawlerTab, /credential_profile:\s*crawlCredentialProfile \|\| undefined/);
  assert.match(crawlerTab, /apiService\.crawlImages\(url, crawlOptions\)/);
  assert.match(crawlerTab, /apiService\.crawlVideos\(url, crawlOptions\)/);

  assert.match(crawlerForm, /crawler-advanced-crawl-card/);
  assert.match(crawlerForm, /crawlerProfiles/);
  assert.match(crawlerForm, /crawlSiteProfile/);
  assert.match(crawlerForm, /crawler-site-profile-select/);
  assert.match(crawlerForm, /crawler-credential-profile-select/);
  assert.match(crawlerForm, /crawlerCredentialProfiles/);
  assert.match(crawlerForm, /crawlCredentialProfile/);
  assert.match(crawlerForm, /crawler-source-governance-panel/);
  assert.match(crawlerForm, /crawlAuthorizationStatus/);
  assert.match(crawlerForm, /crawlIntendedUse/);
  assert.match(crawlerForm, /const crawlTrainingAuthorizationBlocked = crawlIntendedUse === 'training_dataset' && crawlAuthorizationStatus === 'unknown';/);
  assert.match(crawlerForm, /disabled=\{loading \|\| crawlTrainingAuthorizationBlocked\}/);
  assert.match(crawlerForm, /先确认授权/);
  assert.match(crawlerForm, /crawlBrowserFallbackEnabled/);
  assert.match(crawlerForm, /setCrawlBrowserFallbackEnabled/);
  assert.match(crawlerForm, /crawlBrowserScrollSteps/);
  assert.match(crawlerForm, /crawlPaginationEnabled/);
  assert.match(crawlerForm, /crawlPaginationMaxPages/);
  assert.match(crawlerForm, /crawler-pagination-options/);
  assert.match(crawlerStyles, /\.crawler-advanced-crawl-card/);
  assert.match(crawlerStyles, /\.crawler-pagination-options/);
  assert.match(crawlerStyles, /\.crawler-governance-warning/);
});

test('crawler registers collected media into a selected asset workspace', async () => {
  const [crawlerTab, crawlerForm, diagnosticsPanel, crawlerStyles] = await Promise.all([
    readSource('src/components/CrawlerTab.jsx'),
    readSource('src/components/CrawlerForm.jsx'),
    readSource('src/components/CrawlerDiagnosticsPanel.jsx'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(crawlerTab, /const \[assetWorkspaces, setAssetWorkspaces\] = useState\(\[\]\);/);
  assert.match(crawlerTab, /const \[crawlWorkspaceId, setCrawlWorkspaceId\] = useState\(''\);/);
  assert.match(crawlerTab, /apiService\.getAssetWorkspaces\(\{ status: 'active' \}\)/);
  assert.match(crawlerTab, /workspace_id:\s*crawlWorkspaceId \|\| undefined/);
  assert.match(crawlerTab, /setCrawlWorkspaceId\(options\.workspace_id \|\| ''\)/);
  assert.match(crawlerTab, /assetWorkspaces=\{assetWorkspaces\}/);
  assert.match(crawlerTab, /crawlWorkspaceId=\{crawlWorkspaceId\}/);
  assert.match(crawlerTab, /setCrawlWorkspaceId=\{setCrawlWorkspaceId\}/);
  assert.match(crawlerTab, /asset_catalog:\s*response\?\.asset_catalog/);
  assert.match(crawlerTab, /通用资产目录登记/);

  assert.match(crawlerForm, /assetWorkspaces = \[\]/);
  assert.match(crawlerForm, /crawlWorkspaceId = ''/);
  assert.match(crawlerForm, /crawler-workspace-select/);
  assert.match(crawlerForm, /采集数据工作空间/);
  assert.match(crawlerForm, /统一资产池/);

  assert.match(diagnosticsPanel, /diagnostics\.asset_catalog/);
  assert.match(diagnosticsPanel, /通用资产登记/);
  assert.match(diagnosticsPanel, /工作空间/);
  assert.match(crawlerStyles, /\.crawler-workspace-select/);
  assert.match(crawlerStyles, /\.crawler-asset-catalog-summary/);
});

test('crawler manages encrypted database sessions without exposing raw secrets', async () => {
  const [crawlerTab, crawlerForm, sessionManager, apiService] = await Promise.all([
    readSource('src/components/CrawlerTab.jsx'),
    readSource('src/components/CrawlerForm.jsx'),
    readSource('src/components/CrawlerSessionManager.jsx'),
    readSource('src/services/api.js')
  ]);

  assert.match(apiService, /getCrawlerSessions/);
  assert.match(apiService, /importCrawlerSession/);
  assert.match(apiService, /startInteractiveCrawlerSession/);
  assert.match(apiService, /captureInteractiveCrawlerSession/);
  assert.match(apiService, /verifyCrawlerSession/);
  assert.match(apiService, /\/crawler-sessions/);
  assert.match(crawlerTab, /crawlerSessionProfiles/);
  assert.match(crawlerTab, /crawlSessionProfile/);
  assert.match(crawlerTab, /session_profile:\s*crawlSessionProfile/);
  assert.match(crawlerForm, /CrawlerSessionManager/);
  assert.match(sessionManager, /storage_state/);
  assert.match(sessionManager, /打开登录浏览器/);
  assert.match(sessionManager, /保存当前会话/);
  assert.doesNotMatch(sessionManager, /Cookie\s*[:=]|access_token\s*[:=]/);
});

test('crawler preflight recommends settings before downloading assets', async () => {
  const [apiService, crawlerTab, crawlerForm, crawlerStyles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/CrawlerTab.jsx'),
    readSource('src/components/CrawlerForm.jsx'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(apiService, /async preflightCrawl\(url, crawlOptions = \{\}\)/);
  assert.match(apiService, /\/crawl-preflight/);
  assert.match(apiService, /async saveCrawlerSiteProfile\(payload\)/);
  assert.match(apiService, /\/crawler-site-profiles/);
  assert.match(crawlerTab, /const \[crawlPreflight, setCrawlPreflight\] = useState\(null\);/);
  assert.match(crawlerTab, /const \[preflightLoading, setPreflightLoading\] = useState\(false\);/);
  assert.match(crawlerTab, /const \[crawlMediaFilters, setCrawlMediaFilters\] = useState\(null\);/);
  assert.match(crawlerTab, /crawlDiagnostics=\{crawlDiagnostics\}/);
  assert.match(crawlerTab, /const buildCrawlOptions = useCallback/);
  assert.match(crawlerTab, /media_filters:\s*crawlMediaFilters \|\| undefined/);
  assert.match(crawlerTab, /apiService\.preflightCrawl\(url, \{/);
  assert.match(crawlerTab, /media_type:\s*crawlMode/);
  assert.match(crawlerTab, /applyPreflightRecommendation/);
  assert.match(crawlerTab, /savePreflightAsSiteProfile/);
  assert.match(crawlerTab, /apiService\.saveCrawlerSiteProfile/);
  assert.match(crawlerTab, /const sourceUrl = new URL\(url\);/);
  assert.match(crawlerTab, /domain:\s*sourceUrl\.hostname/);
  assert.match(crawlerTab, /source_page_url:\s*url/);
  assert.match(crawlerTab, /preflight_summary:\s*\{/);
  assert.match(crawlerTab, /countMediaFilterEntries\(options\.media_filters\)/);
  assert.match(crawlerTab, /setCrawlSiteProfile\(saved\.id \|\| profileId\)/);
  assert.match(crawlerTab, /setCrawlBrowserFallbackEnabled/);
  assert.match(crawlerTab, /setCrawlPaginationEnabled/);
  assert.match(crawlerTab, /setCrawlMediaFilters\(options\.media_filters\)/);
  assert.match(crawlerForm, /crawler-preflight-panel/);
  assert.match(crawlerForm, /crawlDiagnostics = null/);
  assert.match(crawlerForm, /const crawlNeedsSiteRecovery = Boolean/);
  assert.match(crawlerForm, /crawler-site-recovery-panel/);
  assert.match(crawlerForm, /诊断到未抓到可用媒体/);
  assert.match(crawlerForm, /handlePreflight/);
  assert.match(crawlerForm, /crawlPreflight\?\.candidates\?\.\[crawlMode\]/);
  assert.match(crawlerForm, /候选资源预览/);
  assert.match(crawlerForm, /crawler-preflight-candidate-row/);
  assert.match(crawlerForm, /建议过滤规则/);
  assert.match(crawlerForm, /recommendedMediaFilters/);
  assert.match(crawlerForm, /应用预检建议参数/);
  assert.match(crawlerForm, /保存为站点策略/);
  assert.match(crawlerForm, /savePreflightAsSiteProfile/);
  assert.match(crawlerStyles, /\.crawler-preflight-panel/);
  assert.match(crawlerStyles, /\.crawler-site-recovery-panel/);
  assert.match(crawlerStyles, /\.crawler-site-recovery-actions/);
  assert.match(crawlerStyles, /\.crawler-preflight-metrics/);
  assert.match(crawlerStyles, /\.crawler-preflight-recommendations/);
  assert.match(crawlerStyles, /\.crawler-preflight-candidates/);
  assert.match(crawlerStyles, /\.crawler-preflight-candidate-row/);
  assert.match(crawlerStyles, /\.crawler-media-filter-summary/);
  assert.match(crawlerStyles, /\.crawler-media-filter-grid/);
  assert.match(crawlerStyles, /\.crawler-preflight-actions/);
  assert.match(crawlerStyles, /\.crawler-preflight-save/);
});

test('crawler applies saved site profiles to current crawl controls', async () => {
  const [apiService, crawlerTab, crawlerForm, crawlerStyles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/CrawlerTab.jsx'),
    readSource('src/components/CrawlerForm.jsx'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(apiService, /async getCrawlerSiteProfiles\(options = \{\}\)/);
  assert.match(apiService, /\/crawler-site-profiles\$\{buildQueryString\(options\)\}/);
  assert.match(apiService, /async updateCrawlerSiteProfile\(profileId, payload\)/);
  assert.match(apiService, /method:\s*'PATCH'/);
  assert.match(apiService, /async deleteCrawlerSiteProfile\(profileId\)/);
  assert.match(apiService, /method:\s*'DELETE'/);
  assert.match(crawlerTab, /const \[crawlerSiteProfiles, setCrawlerSiteProfiles\] = useState\(\[\]\);/);
  assert.match(crawlerTab, /apiService\.getCrawlerSiteProfiles\(\{ include_disabled: true \}\)/);
  assert.match(crawlerTab, /setCrawlerSiteProfiles/);
  assert.match(crawlerTab, /handleToggleCrawlerSiteProfile/);
  assert.match(crawlerTab, /apiService\.updateCrawlerSiteProfile/);
  assert.match(crawlerTab, /handleDeleteCrawlerSiteProfile/);
  assert.match(crawlerTab, /apiService\.deleteCrawlerSiteProfile/);
  assert.match(crawlerTab, /const applyCrawlerSiteProfile = useCallback/);
  assert.match(crawlerTab, /crawlerProfiles\.find\(\(profile\) => profile\.id === profileId\)/);
  assert.match(crawlerTab, /setCrawlBrowserFallbackEnabled\(!!profile\.browser_fallback\?\.enabled\)/);
  assert.match(crawlerTab, /setCrawlBrowserScrollSteps\(Number\(profile\.browser_fallback\?\.scroll_steps \|\| 3\)\)/);
  assert.match(crawlerTab, /setCrawlBrowserAutoInteract\(profile\.browser_fallback\?\.auto_interact !== false\)/);
  assert.match(crawlerTab, /setCrawlBrowserSniffEnabled\(profile\.browser_fallback\?\.response_sniff_enabled !== false\)/);
  assert.match(crawlerTab, /setCrawlPaginationEnabled\(!!profile\.pagination\?\.enabled\)/);
  assert.match(crawlerTab, /setCrawlPaginationMaxPages\(Number\(profile\.pagination\?\.max_pages \|\| 3\)\)/);
  assert.match(crawlerTab, /setCrawlMediaFilters\(profile\.media_filters \|\| null\)/);
  assert.match(crawlerTab, /if \(crawlSiteProfile\) \{/);
  assert.match(crawlerTab, /applyCrawlerSiteProfile\(crawlSiteProfile\)/);
  assert.match(crawlerForm, /crawlerSiteProfiles = \[\]/);
  assert.match(crawlerForm, /crawler-site-profile-manager/);
  assert.match(crawlerForm, /站点规则管理/);
  assert.match(crawlerForm, /onToggleSiteProfile/);
  assert.match(crawlerForm, /onDeleteSiteProfile/);
  assert.match(crawlerForm, /profile\.preflight_summary/);
  assert.match(crawlerForm, /profile\.source_page_url/);
  assert.match(crawlerStyles, /\.crawler-site-profile-manager/);
  assert.match(crawlerStyles, /\.crawler-site-profile-card/);
  assert.match(crawlerStyles, /\.crawler-site-profile-actions/);
});

test('crawler exposes DOM selector overrides for site-specific extraction', async () => {
  const [crawlerTab, crawlerForm, crawlerStyles] = await Promise.all([
    readSource('src/components/CrawlerTab.jsx'),
    readSource('src/components/CrawlerForm.jsx'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(crawlerTab, /function parseDomSelectors\(value\)/);
  assert.match(crawlerTab, /const \[crawlDomSelectorsText, setCrawlDomSelectorsText\] = useState\(''\);/);
  assert.match(crawlerTab, /dom_selectors:\s*parseDomSelectors\(crawlDomSelectorsText\)/);
  assert.match(crawlerTab, /setCrawlDomSelectorsText\(\(profile\.dom_selectors \|\| \[\]\)\.join\('\\n'\)\)/);
  assert.match(crawlerTab, /setCrawlDomSelectorsText\(\(options\.dom_selectors \|\| \[\]\)\.join\('\\n'\)\)/);
  assert.match(crawlerTab, /crawlDomSelectorsText=\{crawlDomSelectorsText\}/);
  assert.match(crawlerTab, /setCrawlDomSelectorsText=\{setCrawlDomSelectorsText\}/);

  assert.match(crawlerForm, /crawler-dom-selector-panel/);
  assert.match(crawlerForm, /crawlDomSelectorsText/);
  assert.match(crawlerForm, /setCrawlDomSelectorsText/);
  assert.match(crawlerForm, /textarea/);
  assert.match(crawlerForm, /CSS 选择器/);
  assert.match(crawlerStyles, /\.crawler-dom-selector-panel/);
  assert.match(crawlerStyles, /\.crawler-dom-selector-input/);
});

test('crawler turns preflight output into an actionable site adaptation panel', async () => {
  const [crawlerForm, crawlerStyles] = await Promise.all([
    readSource('src/components/CrawlerForm.jsx'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(crawlerForm, /const preflightDomSelectors = preflightOptions\.dom_selectors \|\| \[\];/);
  assert.match(crawlerForm, /const recommendedMediaFilterCount = recommendedMediaFilters/);
  assert.match(crawlerForm, /const hasSiteAdaptationRecommendation = Boolean\(crawlPreflight\?\.recommended_options\)/);
  assert.match(crawlerForm, /crawler-site-adaptation-panel/);
  assert.match(crawlerForm, /crawler-site-adaptation-grid/);
  assert.match(crawlerForm, /crawler-site-adaptation-selectors/);
  assert.match(crawlerForm, /crawler-site-adaptation-apply/);
  assert.match(crawlerForm, /onClick=\{applyPreflightRecommendation\}/);
  assert.match(crawlerForm, /preflightDomSelectors\.join\(', '\)/);

  assert.match(crawlerStyles, /\.crawler-site-adaptation-panel/);
  assert.match(crawlerStyles, /\.crawler-site-adaptation-grid/);
  assert.match(crawlerStyles, /\.crawler-site-adaptation-apply/);
});

test('crawler shows persisted crawl job history', async () => {
  const [apiService, crawlerTab, crawlerForm, jobList, crawlerStyles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/CrawlerTab.jsx'),
    readSource('src/components/CrawlerForm.jsx'),
    readSource('src/components/CrawlerJobList.jsx'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(apiService, /async getCrawlJobs\(options = \{\}\)/);
  assert.match(apiService, /\/crawl-jobs/);
  assert.match(apiService, /async getCrawlJob\(jobId, options = \{\}\)/);
  assert.match(apiService, /\/crawl-jobs\/\$\{encodeURIComponent\(jobId\)\}\$\{buildQueryString\(options\)\}/);
  assert.match(apiService, /async getCrawlJobRetryRequest\(jobId\)/);
  assert.match(apiService, /\/crawl-jobs\/\$\{encodeURIComponent\(jobId\)\}\/retry-request/);
  assert.match(apiService, /async retryCrawlJob\(jobId\)/);
  assert.match(apiService, /\/crawl-jobs\/\$\{encodeURIComponent\(jobId\)\}\/retry/);
  assert.match(apiService, /async retryCrawlJobs\(jobIds\)/);
  assert.match(apiService, /\/crawl-jobs\/retry-batch/);
  assert.match(apiService, /JSON\.stringify\(\{ job_ids: jobIds \}\)/);
  assert.match(apiService, /async createCrawlBatch\(payload\)/);
  assert.match(apiService, /\/crawl-batch/);
  assert.match(apiService, /async discoverCrawlLinks\(payload\)/);
  assert.match(apiService, /\/crawl-discover/);
  assert.match(apiService, /async executeCrawlJob\(jobId\)/);
  assert.match(apiService, /\/crawl-jobs\/\$\{encodeURIComponent\(jobId\)\}\/execute/);
  assert.match(apiService, /async cancelCrawlJob\(jobId\)/);
  assert.match(apiService, /\/crawl-jobs\/\$\{encodeURIComponent\(jobId\)\}\/cancel/);
  assert.match(apiService, /async executeNextCrawlJob\(options = \{\}\)/);
  assert.match(apiService, /\/crawl-jobs\/execute-next/);
  assert.match(apiService, /async executeQueuedCrawlJobs\(options = \{\}\)/);
  assert.match(apiService, /\/crawl-jobs\/execute-queued/);
  assert.match(apiService, /async startCrawlerQueueWorker\(options = \{\}\)/);
  assert.match(apiService, /\/crawl-jobs\/queue-worker\/start/);
  assert.match(apiService, /async getCrawlerQueueWorkerStatus\(\)/);
  assert.match(apiService, /\/crawl-jobs\/queue-worker\/status/);
  assert.match(apiService, /async stopCrawlerQueueWorker\(\)/);
  assert.match(apiService, /\/crawl-jobs\/queue-worker\/stop/);
  assert.match(crawlerTab, /import CrawlerJobList from '\.\/CrawlerJobList';/);
  assert.match(crawlerTab, /const \[crawlJobs, setCrawlJobs\] = useState\(\[\]\);/);
  assert.match(crawlerTab, /const \[crawlJobStatusFilter, setCrawlJobStatusFilter\] = useState\(''\);/);
  assert.match(crawlerTab, /const \[selectedCrawlJob, setSelectedCrawlJob\] = useState\(null\);/);
  assert.match(crawlerTab, /const \[crawlJobDetailLoading, setCrawlJobDetailLoading\] = useState\(false\);/);
  assert.match(crawlerTab, /const \[queueWorkerStatus, setQueueWorkerStatus\] = useState\(null\);/);
  assert.match(crawlerTab, /const \[queueWorkerLoading, setQueueWorkerLoading\] = useState\(false\);/);
  assert.match(crawlerTab, /const \[crawlBatchUrls, setCrawlBatchUrls\] = useState\(''\);/);
  assert.match(crawlerTab, /apiService\.getCrawlJobs\(\{ limit: 12, status: crawlJobStatusFilter \|\| undefined \}\)/);
  assert.match(crawlerTab, /apiService\.getCrawlerQueueWorkerStatus\(\)/);
  assert.match(crawlerTab, /handleCreateCrawlBatch/);
  assert.match(crawlerTab, /apiService\.createCrawlBatch/);
  assert.match(crawlerTab, /handleDiscoverCrawlLinks/);
  assert.match(crawlerTab, /apiService\.discoverCrawlLinks/);
  assert.match(crawlerTab, /handleExecuteCrawlJob/);
  assert.match(crawlerTab, /apiService\.executeCrawlJob/);
  assert.match(crawlerTab, /handleCancelCrawlJob/);
  assert.match(crawlerTab, /apiService\.cancelCrawlJob/);
  assert.match(crawlerTab, /handleExecuteNextCrawlJob/);
  assert.match(crawlerTab, /apiService\.executeNextCrawlJob/);
  assert.match(crawlerTab, /handleExecuteQueuedCrawlJobs/);
  assert.match(crawlerTab, /apiService\.executeQueuedCrawlJobs/);
  assert.match(crawlerTab, /handleStartCrawlerQueueWorker/);
  assert.match(crawlerTab, /apiService\.startCrawlerQueueWorker/);
  assert.match(crawlerTab, /handleStopCrawlerQueueWorker/);
  assert.match(crawlerTab, /apiService\.stopCrawlerQueueWorker/);
  assert.match(crawlerTab, /handleOpenCrawlJobDetail/);
  assert.match(crawlerTab, /apiService\.getCrawlJob\(jobId, \{ include_retry: true \}\)/);
  assert.match(crawlerTab, /handleCloseCrawlJobDetail/);
  assert.match(crawlerTab, /restoreCrawlJobOptions/);
  assert.match(crawlerTab, /apiService\.getCrawlJobRetryRequest\(jobId\)/);
  assert.match(crawlerTab, /handleRetryCrawlJob/);
  assert.match(crawlerTab, /apiService\.retryCrawlJob\(jobId\)/);
  assert.match(crawlerTab, /handleRetryCrawlJobs/);
  assert.match(crawlerTab, /apiService\.retryCrawlJobs\(jobIds\)/);
  assert.match(crawlerTab, /setUrl\(retryRequest\.url \|\| ''\)/);
  assert.match(crawlerTab, /setCrawlMediaFilters\(options\.media_filters \|\| null\)/);
  assert.match(crawlerTab, /crawlBatchUrls=\{crawlBatchUrls\}/);
  assert.match(crawlerTab, /handleCreateCrawlBatch=\{handleCreateCrawlBatch\}/);
  assert.match(crawlerTab, /onExecuteJob=\{handleExecuteCrawlJob\}/);
  assert.match(crawlerTab, /onCancelJob=\{handleCancelCrawlJob\}/);
  assert.match(crawlerTab, /onExecuteNext=\{handleExecuteNextCrawlJob\}/);
  assert.match(crawlerTab, /onExecuteQueue=\{handleExecuteQueuedCrawlJobs\}/);
  assert.match(crawlerTab, /onStartWorker=\{handleStartCrawlerQueueWorker\}/);
  assert.match(crawlerTab, /onStopWorker=\{handleStopCrawlerQueueWorker\}/);
  assert.match(crawlerTab, /queueWorkerStatus=\{queueWorkerStatus\}/);
  assert.match(crawlerTab, /statusFilter=\{crawlJobStatusFilter\}/);
  assert.match(crawlerTab, /onStatusFilterChange=\{setCrawlJobStatusFilter\}/);
  assert.match(crawlerTab, /selectedJob=\{selectedCrawlJob\}/);
  assert.match(crawlerTab, /detailLoading=\{crawlJobDetailLoading\}/);
  assert.match(crawlerTab, /onOpenJobDetail=\{handleOpenCrawlJobDetail\}/);
  assert.match(crawlerTab, /onCloseJobDetail=\{handleCloseCrawlJobDetail\}/);
  assert.match(crawlerTab, /onRestoreJob=\{restoreCrawlJobOptions\}/);
  assert.match(crawlerTab, /onRetryJob=\{handleRetryCrawlJob\}/);
  assert.match(crawlerTab, /onRetryJobs=\{handleRetryCrawlJobs\}/);
  assert.match(crawlerTab, /<CrawlerJobList/);
  assert.match(crawlerForm, /crawler-batch-panel/);
  assert.match(crawlerForm, /handleCreateCrawlBatch/);
  assert.match(crawlerForm, /handleDiscoverCrawlLinks/);
  assert.match(crawlerForm, /crawlBatchUrls/);
  assert.match(crawlerForm, /发现同站链接/);
  assert.match(crawlerForm, /setCrawlBatchUrls/);
  assert.match(crawlerStyles, /\.crawler-discover-button/);
  assert.match(jobList, /crawler-job-panel/);
  assert.match(jobList, /STATUS_LABELS/);
  assert.match(jobList, /queued:\s*'排队中'/);
  assert.match(jobList, /canceled:\s*'已取消'/);
  assert.match(jobList, /status === 'queued'/);
  assert.match(jobList, /status === 'canceled'/);
  assert.match(jobList, /onExecuteJob/);
  assert.match(jobList, /onCancelJob/);
  assert.match(jobList, /onExecuteNext/);
  assert.match(jobList, /onExecuteQueue/);
  assert.match(jobList, /onStartWorker/);
  assert.match(jobList, /onStopWorker/);
  assert.match(jobList, /queueWorkerStatus/);
  assert.match(jobList, /statusFilter = ''/);
  assert.match(jobList, /selectedJob = null/);
  assert.match(jobList, /detailLoading = false/);
  assert.match(jobList, /onStatusFilterChange = \(\) => \{\}/);
  assert.match(jobList, /onOpenJobDetail = \(\) => \{\}/);
  assert.match(jobList, /onCloseJobDetail = \(\) => \{\}/);
  assert.match(jobList, /JOB_STATUS_FILTERS/);
  assert.match(jobList, /crawler-job-filter-select/);
  assert.match(jobList, /crawler-job-summary-grid/);
  assert.match(jobList, /jobStats/);
  assert.match(jobList, /failedJobs/);
  assert.match(jobList, /crawler-job-failure-panel/);
  assert.match(jobList, /crawler-job-detail-button/);
  assert.match(jobList, /crawler-job-detail-backdrop/);
  assert.match(jobList, /crawler-job-detail-modal/);
  assert.match(jobList, /crawler-job-detail-grid/);
  assert.match(jobList, /crawler-job-detail-json/);
  assert.match(jobList, /selectedJob\.request_options/);
  assert.match(jobList, /selectedJob\.source_governance/);
  assert.match(jobList, /selectedJob\.diagnostics/);
  assert.match(jobList, /selectedJob\.retry_request/);
  assert.match(jobList, /selectedJob\.manifest_path/);
  assert.match(jobList, /onOpenJobDetail\(job\)/);
  assert.match(jobList, /job\.diagnostics/);
  assert.match(jobList, /queueWorkerStatus\?\.last_error/);
  assert.match(jobList, /crawler-job-execute/);
  assert.match(jobList, /crawler-job-cancel/);
  assert.match(jobList, /crawler-job-execute-next/);
  assert.match(jobList, /crawler-job-execute-queue/);
  assert.match(jobList, /crawler-job-worker-start/);
  assert.match(jobList, /crawler-job-worker-stop/);
  assert.match(jobList, /crawler-job-worker-status/);
  assert.match(jobList, /saved_count/);
  assert.match(jobList, /imported_count/);
  assert.match(jobList, /attempt_count/);
  assert.match(jobList, /max_attempts/);
  assert.match(jobList, /next_attempt_at/);
  assert.match(jobList, /尝试/);
  assert.match(jobList, /下次重试/);
  assert.match(jobList, /onRestoreJob/);
  assert.match(jobList, /onRetryJob/);
  assert.match(jobList, /onRetryJobs/);
  assert.match(jobList, /selectedRetryJobIds/);
  assert.match(jobList, /toggleRetrySelection/);
  assert.match(jobList, /crawler-job-select/);
  assert.match(jobList, /crawler-job-bulk-retry/);
  assert.match(jobList, /重新入队选中项/);
  assert.match(jobList, /RETRYABLE_JOB_STATUSES/);
  assert.match(jobList, /RETRYABLE_JOB_STATUSES\.has\(job\.status\)/);
  assert.match(jobList, /RETRYABLE_JOB_STATUSES\.has\(selectedJob\.status\)/);
  assert.match(jobList, /重新入队/);
  assert.match(jobList, /恢复参数/);
  assert.match(jobList, /取消任务/);
  assert.match(jobList, /crawler-job-retry/);
  assert.match(crawlerStyles, /\.crawler-job-panel/);
  assert.match(crawlerStyles, /\.crawler-job-card/);
  assert.match(crawlerStyles, /\.crawler-job-card\.is-queued/);
  assert.match(crawlerStyles, /\.crawler-job-card\.is-canceled/);
  assert.match(crawlerStyles, /\.crawler-batch-panel/);
  assert.match(crawlerStyles, /\.crawler-job-execute/);
  assert.match(crawlerStyles, /\.crawler-job-cancel/);
  assert.match(crawlerStyles, /\.crawler-job-execute-next/);
  assert.match(crawlerStyles, /\.crawler-job-execute-queue/);
  assert.match(crawlerStyles, /\.crawler-job-worker-start/);
  assert.match(crawlerStyles, /\.crawler-job-worker-stop/);
  assert.match(crawlerStyles, /\.crawler-job-worker-status/);
  assert.match(crawlerStyles, /\.crawler-job-filter-select/);
  assert.match(crawlerStyles, /\.crawler-job-summary-grid/);
  assert.match(crawlerStyles, /\.crawler-job-failure-panel/);
  assert.match(crawlerStyles, /\.crawler-job-detail-button/);
  assert.match(crawlerStyles, /\.crawler-job-detail-backdrop/);
  assert.match(crawlerStyles, /\.crawler-job-detail-modal/);
  assert.match(crawlerStyles, /\.crawler-job-detail-grid/);
  assert.match(crawlerStyles, /\.crawler-job-detail-json/);
  assert.match(crawlerStyles, /\.crawler-job-retry/);
});

test('crawler mobile layout expands task history instead of trapping it in an inner scroller', async () => {
  const [appStyles, crawlerStyles] = await Promise.all([
    readSource('src/App.css'),
    readSource('src/components/CrawlerTab.css')
  ]);

  assert.match(
    appStyles,
    /@media screen and \(max-width: 768px\)[\s\S]*?\.crawler-container[\s\S]*?height:\s*auto;[\s\S]*?overflow:\s*visible;/
  );
  assert.match(
    crawlerStyles,
    /@media screen and \(max-width: 768px\)[\s\S]*?\.crawler-left-column[\s\S]*?overflow-y:\s*visible;/
  );
});

test('components do not bypass the shared API client', async () => {
  const sources = await Promise.all([
    readSource('src/components/ActiveLearningDashboard.jsx'),
    readSource('src/components/ConsensusDiagnosticsHUD.jsx'),
    readSource('src/components/LabelerTab.jsx'),
    readSource('src/components/ProcessorTab.jsx')
  ]);

  for (const source of sources) {
    assert.doesNotMatch(source, /(?<!api)fetch\(/);
  }
});

test('browser model asset URL uses the allowlisted backend route', async () => {
  const source = await readSource('src/hooks/useOrtWebFitting.js');
  assert.match(source, /\/model-assets\/bbox_fitter\.onnx/);
  assert.doesNotMatch(source, /\/models\/bbox_fitter\.onnx/);
});

test('operational dashboards never invent fallback metrics', async () => {
  const activeLearning = await readSource('src/components/ActiveLearningDashboard.jsx');

  assert.doesNotMatch(activeLearning, /Math\.random/);
});

test('dashboard surfaces workspace lifecycle summary from backend', async () => {
  const [apiService, dashboardTab, styles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/DashboardTab.jsx'),
    readSource('src/App.css')
  ]);

  assert.match(apiService, /getWorkspaceLifecycleSummary/);
  assert.match(apiService, /\/integration\/workspace-lifecycle\/summary/);
  assert.match(dashboardTab, /const \[workspaceLifecycle, setWorkspaceLifecycle\] = useState\(null\);/);
  assert.match(dashboardTab, /apiService\.getWorkspaceLifecycleSummary\(\)/);
    assert.match(dashboardTab, /workspaceLifecycleResult/);
    assert.match(dashboardTab, /dashboard-lifecycle-panel/);
    assert.match(dashboardTab, /dashboard-lifecycle-stage-grid/);
    assert.match(dashboardTab, /data_quality: '数据质量'/);
    assert.match(dashboardTab, /repair_missing_files: '修复缺失文件'/);
    assert.match(dashboardTab, /missing_file_count/);
    assert.match(dashboardTab, /handoff_training_package|collect_data/);
    assert.doesNotMatch(dashboardTab, /start_training:\s*'启动训练'/);
  assert.match(styles, /\.dashboard-lifecycle-panel/);
  assert.match(styles, /\.dashboard-lifecycle-stage-grid/);
});

test('dashboard presents one unified data preparation overview instead of repeated metric cards', async () => {
  const [dashboard, styles] = await Promise.all([
    readSource('src/components/DashboardTab.jsx'),
    readSource('src/App.css')
  ]);

  assert.match(dashboard, /function PlatformOverview/);
  assert.match(dashboard, /dashboard-overview-panel/);
  assert.match(dashboard, /dashboard-overview-metrics/);
  assert.match(dashboard, /ready_dataset_version_count/);
  assert.match(dashboard, /可交付版本/);
  assert.doesNotMatch(dashboard, /function StatCard|<StatCard/);
  assert.doesNotMatch(dashboard, /dashboard-lifecycle-kicker|Workspace Lifecycle/);

  assert.match(styles, /\.dashboard-overview-panel/);
  assert.match(styles, /\.dashboard-overview-metrics/);
  assert.match(styles, /\.dashboard-overview-metric/);
  assert.match(styles, /@media screen and \(max-width: 768px\)[\s\S]*?\.dashboard-overview-metrics/);
});

test('dashboard background refresh keeps the asset workbench mounted', async () => {
  const dashboardTab = await readSource('src/components/DashboardTab.jsx');

  assert.match(dashboardTab, /const \[hasLoadedOnce, setHasLoadedOnce\] = useState\(false\);/);
  assert.match(dashboardTab, /setHasLoadedOnce\(true\);/);
  assert.match(dashboardTab, /if \(loading && !hasLoadedOnce\)/);
  assert.doesNotMatch(dashboardTab, /if \(loading && stats\.totalImages === 0\)/);
});

test('dashboard renders backend-driven workflow progress for the platform chain', async () => {
  const [dashboardTab, styles] = await Promise.all([
    readSource('src/components/DashboardTab.jsx'),
    readSource('src/App.css')
  ]);

  assert.match(dashboardTab, /const workflowProgress = workspaceLifecycle\?\.workflow_progress/);
  assert.match(dashboardTab, /dashboard-workflow-progress/);
  assert.match(dashboardTab, /workflowProgress\?\.completion_percent/);
  assert.match(dashboardTab, /workflowProgress\?\.current_stage_label/);
  assert.match(dashboardTab, /workflowProgressStages\.map/);
  assert.match(dashboardTab, /stage\.label/);
  assert.match(dashboardTab, /stage\.locked_by_prior_stage/);
  assert.match(dashboardTab, /stage\.intrinsic_complete/);
  assert.doesNotMatch(dashboardTab, /start_training|fineTune/);
  assert.match(styles, /\.dashboard-workflow-progress/);
  assert.match(styles, /\.dashboard-workflow-step\.is-current/);
  assert.match(styles, /\.dashboard-workflow-step\.is-locked/);
});

test('dashboard workflow CTA prefers workflow progress next action over legacy lifecycle actions', async () => {
  const dashboardTab = await readSource('src/components/DashboardTab.jsx');

  assert.match(
    dashboardTab,
    /const workflowProgressNextAction = workflowProgress\?\.next_action;/
  );
  assert.match(
    dashboardTab,
    /const lifecycleNextAction = workflowProgressNextAction \|\| safeArray\(workspaceLifecycle\?\.next_actions\)\[0\];/
  );
});

test('dashboard surfaces generic training preparation summary from backend', async () => {
  const [apiService, dashboardTab, styles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/DashboardTab.jsx'),
    readSource('src/App.css')
  ]);

  assert.match(apiService, /getTrainingPreparationSummary/);
  assert.match(apiService, /\/integration\/training-preparation\/summary/);
  assert.match(apiService, /refreshTrainingPreparationSummary/);
  assert.match(apiService, /\/integration\/training-preparation\/summary\/refresh/);
  assert.match(dashboardTab, /const \[trainingPreparation, setTrainingPreparation\] = useState\(null\);/);
  assert.match(dashboardTab, /const \[trainingPreparationRefreshing, setTrainingPreparationRefreshing\] = useState\(false\);/);
  assert.match(dashboardTab, /apiService\.getTrainingPreparationSummary\(\)/);
  assert.match(dashboardTab, /handleRefreshTrainingPreparation/);
  assert.match(dashboardTab, /apiService\.refreshTrainingPreparationSummary\(\)/);
  assert.match(dashboardTab, /trainingPreparationResult/);
  assert.match(dashboardTab, /dashboard-training-prep-panel/);
  assert.match(dashboardTab, /dashboard-training-prep-grid/);
  assert.match(dashboardTab, /dashboard-training-prep-meta/);
  assert.match(dashboardTab, /snapshot\?\.cache_hit/);
  assert.match(dashboardTab, /snapshot\?\.generated_at/);
  assert.match(dashboardTab, /TRAINING_PREPARATION_STALE_REASON_LABELS/);
  assert.match(dashboardTab, /source_changed: '数据或配置已更新'/);
  assert.match(dashboardTab, /ttl_expired: '快照已过期'/);
  assert.match(dashboardTab, /snapshot\?\.stale_reasons/);
  assert.match(dashboardTab, /dashboard-training-prep-refresh-reasons/);
  assert.match(dashboardTab, /recommended\?\.task_type/);
  assert.match(dashboardTab, /recommended\?\.export_format/);
  assert.match(dashboardTab, /current_dataset_ready/);
  assert.match(dashboardTab, /create_dataset_version|handoff_training_package/);
  assert.doesNotMatch(dashboardTab, /start_training:\s*'启动训练'/);
  assert.match(styles, /\.dashboard-training-prep-panel/);
  assert.match(styles, /\.dashboard-training-prep-grid/);
  assert.match(styles, /\.dashboard-training-prep-meta/);
  assert.match(styles, /\.dashboard-training-prep-refresh/);
});

test('dashboard registers modality-neutral assets from configured capabilities', async () => {
  const [apiService, dashboardTab, assetPanel, workbench, jobQueue, styles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/DashboardTab.jsx'),
    readSource('src/components/AssetCatalogPanel.jsx'),
    readSource('src/components/GenericAssetWorkbench.jsx'),
    readSource('src/components/GenericAssetJobQueue.jsx'),
    readSource('src/App.css')
  ]);

  assert.match(apiService, /getAssetCapabilities/);
  assert.match(apiService, /\/assets\/capabilities/);
  assert.match(apiService, /registerAsset/);
  assert.match(apiService, /getAssets/);
  assert.match(apiService, /getAssetWorkspaces/);
  assert.match(apiService, /createAssetWorkspace/);
  assert.match(apiService, /\/assets\/workspaces/);
  assert.match(apiService, /getAssetAnnotations/);
  assert.match(apiService, /addAssetAnnotation/);
  assert.match(apiService, /updateAssetStatus/);
  assert.match(apiService, /createAssetDerivation/);
  assert.match(apiService, /getAssetLineage/);
  assert.match(apiService, /createAssetProcessingJob/);
  assert.match(apiService, /getAssetProcessingJobs/);
  assert.match(apiService, /getAssetProcessingJobEvents/);
  assert.match(apiService, /\/assets\/processing-jobs\/\$\{encodeURIComponent\(jobId\)\}\/events/);
  assert.match(apiService, /getAssetProcessingJobSummary/);
  assert.match(apiService, /\/assets\/processing-jobs\/summary/);
  assert.match(apiService, /async getAssetProcessingJobSummary\(options = \{\}\)/);
  assert.match(apiService, /\/assets\/processing-jobs\/summary\$\{buildQueryString\(options\)\}/);
  assert.match(apiService, /heartbeatAssetProcessingJob/);
  assert.match(apiService, /getProcessingOperators/);
  assert.match(apiService, /getProcessingWorkers/);
  assert.match(apiService, /method:\s*'POST'/);
  assert.match(dashboardTab, /import AssetCatalogPanel from '\.\/AssetCatalogPanel';/);
  assert.match(dashboardTab, /<AssetCatalogPanel/);
  assert.match(dashboardTab, /onRegistered=\{loadDashboardData\}/);
  assert.match(assetPanel, /apiService\.getAssetCapabilities\(\)/);
  assert.match(assetPanel, /apiService\.getAssetWorkspaces\(\)/);
  assert.match(assetPanel, /apiService\.createAssetWorkspace/);
  assert.match(assetPanel, /apiService\.registerAsset/);
  assert.match(assetPanel, /selectedWorkspaceId/);
  assert.match(assetPanel, /workspace_id:\s*selectedWorkspaceId/);
  assert.match(assetPanel, /capabilities\?\.supported_modalities/);
  assert.match(assetPanel, /supportedModalities\.map/);
  assert.match(assetPanel, /capabilities\?\.supported_source_types/);
  assert.match(assetPanel, /supportedSourceTypes\.map/);
  assert.match(assetPanel, /asset-catalog-registration-form/);
  assert.match(assetPanel, /asset-local-upload-form/);
  assert.match(assetPanel, /apiService\.uploadAsset/);
  assert.match(assetPanel, /capabilities\?\.upload\?\.allowed_extensions_by_modality/);
  assert.match(assetPanel, /key=\{localUploadModality\}/);
  assert.match(apiService, /async uploadAsset\(file,\s*modality,\s*workspaceId = '',\s*onProgress = \(\) => \{\}\)/);
  assert.match(apiService, /workspace_id:\s*options\.workspaceId \|\| undefined/);
  assert.match(assetPanel, /asset-workspace-selector/);
  assert.match(assetPanel, /<GenericAssetWorkbench/);
  assert.match(workbench, /apiService\.getAssets/);
  assert.match(workbench, /workspaceId/);
  assert.match(workbench, /workspace_id:\s*workspaceId/);
  assert.match(workbench, /apiService\.getAssetAnnotations/);
  assert.match(workbench, /apiService\.addAssetAnnotation/);
  assert.match(workbench, /apiService\.updateAssetStatus/);
  assert.match(workbench, /apiService\.createAssetDerivation/);
  assert.match(workbench, /apiService\.getAssetLineage/);
  assert.match(workbench, /<GenericAssetJobQueue/);
  assert.match(workbench, /workspaceId=\{workspaceId\}/);
  assert.match(jobQueue, /max_attempts/);
  assert.match(jobQueue, /attempt_count/);
  assert.match(jobQueue, /lease_expires_at/);
  assert.match(jobQueue, /getProcessingOperators/);
  assert.match(jobQueue, /selectedModality/);
  assert.match(jobQueue, /workspaceId/);
  assert.match(jobQueue, /buildOperatorParameterDefaults/);
  assert.match(jobQueue, /parameter_schema/);
  assert.match(jobQueue, /ProcessingWorkerStatusPanel/);
  assert.match(jobQueue, /ProcessingJobSummaryPanel/);
  assert.match(jobQueue, /workspaceId=\{workspaceId\}/);
  assert.match(jobQueue, /ProcessingJobEventTimeline/);
  assert.match(workbench, /selectedModality=\{selectedModality\}/);
  const workerPanel = await readSource('src/components/ProcessingWorkerStatusPanel.jsx');
  assert.match(workerPanel, /getProcessingWorkers/);
  assert.match(workerPanel, /online_count/);
  assert.match(workerPanel, /offline_count/);
  const jobSummaryPanel = await readSource('src/components/ProcessingJobSummaryPanel.jsx');
  assert.match(jobSummaryPanel, /getAssetProcessingJobSummary/);
  assert.match(jobSummaryPanel, /workspaceId = ''/);
  assert.match(jobSummaryPanel, /workspace_id:\s*workspaceId/);
  assert.match(jobSummaryPanel, /coverage_gaps/);
  assert.match(jobSummaryPanel, /stale_running_count/);
  assert.match(jobSummaryPanel, /oldest_queued_age_seconds/);
  const eventTimeline = await readSource('src/components/ProcessingJobEventTimeline.jsx');
  assert.match(eventTimeline, /getAssetProcessingJobEvents/);
  assert.match(eventTimeline, /event_type/);
  assert.match(eventTimeline, /details/);
  assert.match(styles, /\.processing-worker-status-panel/);
  assert.match(styles, /\.processing-job-summary-panel/);
  assert.match(styles, /\.processing-job-event-timeline/);
  assert.match(workbench, /generic-asset-annotation-form/);
  assert.match(workbench, /generic-asset-derivation-form/);
  assert.doesNotMatch(assetPanel, /<option value="audio">|<option value="pointcloud">/);
  assert.match(styles, /\.asset-catalog-panel/);
  assert.match(styles, /\.asset-catalog-registration-form/);
  assert.match(styles, /\.asset-workspace-selector/);
  assert.match(styles, /\.generic-asset-workbench/);
  assert.match(styles, /\.generic-asset-job-queue/);
});

test('generic asset workbench offers config-driven annotation templates', async () => {
  const workbench = await readSource('src/components/GenericAssetWorkbench.jsx');

  assert.match(workbench, /annotation_templates/);
  assert.match(workbench, /default_annotation_type_by_modality/);
  assert.match(workbench, /annotationTemplates/);
  assert.match(workbench, /selectedModality/);
  assert.match(workbench, /payload_template/);
  assert.match(workbench, /required_payload_fields/);
  assert.match(workbench, /JSON\.stringify\(template\.payload_template/);
  assert.match(workbench, /<select\s+name="annotation_type"/);
  assert.match(workbench, /标注模板/);
  assert.match(workbench, /必填字段/);
});

test('generic asset workbench uses a modular structured payload editor', async () => {
  const workbench = await readSource('src/components/GenericAssetWorkbench.jsx');

  assert.match(workbench, /import AnnotationPayloadEditor from '\.\/asset\/AnnotationPayloadEditor';/);
  assert.match(workbench, /<AnnotationPayloadEditor/);
  assert.match(workbench, /onValidityChange/);

  const [editor, styles] = await Promise.all([
    readSource('src/components/asset/AnnotationPayloadEditor.jsx'),
    readSource('src/App.css')
  ]);
  assert.match(editor, /结构化表单/);
  assert.match(editor, /JSON 模式/);
  assert.match(editor, /template\.fields/);
  assert.match(editor, /const EMPTY_FIELDS = \[\];/);
  assert.match(editor, /\? template\.fields : EMPTY_FIELDS/);
  assert.match(editor, /aria-pressed/);
  assert.match(styles, /\.annotation-payload-editor/);
  assert.match(styles, /\.annotation-payload-mode-switch/);
});

test('generic asset workbench refreshes lineage after local processing jobs change', async () => {
  const workbench = await readSource('src/components/GenericAssetWorkbench.jsx');
  const handler = workbench.match(
    /const handleProcessingJobChanged = useCallback\(async \(\) => \{[\s\S]*?\}, \[[^\]]+\]\);/
  );

  assert.ok(handler, 'processing job change handler should be present');
  assert.match(handler[0], /loadAssets\(selectedAssetId\)/);
  assert.match(handler[0], /loadAssetDetails\(selectedAssetId\)/);
  assert.match(handler[0], /onChanged\(\)/);
});

test('generic asset workbench exposes annotation quality and atomic batch annotation flow', async () => {
  const [apiService, workbench, styles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/GenericAssetWorkbench.jsx'),
    readSource('src/App.css')
  ]);

  assert.match(apiService, /getAssetAnnotationQuality/);
  assert.match(apiService, /\/assets\/annotation-quality/);
  assert.match(apiService, /addAssetAnnotationsBatch/);
  assert.match(apiService, /\/assets\/annotations\/batch/);
  assert.match(workbench, /qualityReport/);
  assert.match(workbench, /selectedBatchAssetIds/);
  assert.match(workbench, /apiService\.getAssetAnnotationQuality/);
  assert.match(workbench, /apiService\.addAssetAnnotationsBatch/);
  assert.match(workbench, /Promise\.all/);
  assert.match(workbench, /标注质量门禁/);
  assert.match(workbench, /批量保存标注/);
  assert.match(workbench, /generic-asset-quality-panel/);
  assert.match(workbench, /generic-asset-batch-toggle/);
  assert.match(styles, /\.generic-asset-quality-panel/);
  assert.match(styles, /\.generic-asset-batch-toolbar/);
  assert.match(styles, /\.generic-asset-batch-toggle/);
});

test('dashboard exposes persisted storage integrity status and manual refresh', async () => {
  const [apiService, dashboardTab, styles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/DashboardTab.jsx'),
    readSource('src/App.css')
  ]);

  assert.match(apiService, /startStorageIntegrityScan/);
  assert.match(apiService, /\/assets\/storage-integrity\/scans/);
  assert.match(apiService, /getStorageIntegrityStatus/);
  assert.match(apiService, /\/assets\/storage-integrity\/status/);
  assert.match(dashboardTab, /storageIntegrityScanning/);
  assert.match(dashboardTab, /handleStorageIntegrityScan/);
  assert.match(dashboardTab, /apiService\.startStorageIntegrityScan\(\)/);
  assert.match(dashboardTab, /snapshot_stale/);
  assert.match(dashboardTab, /scan_progress_percent/);
  assert.match(dashboardTab, /立即扫描|重新扫描/);
  assert.match(styles, /\.dashboard-integrity-actions/);
  assert.match(styles, /\.dashboard-integrity-progress/);
});

test('health panel uses the authenticated API client instead of EventSource', async () => {
  const source = await readSource('src/components/SystemHealthPanel.jsx');
  assert.doesNotMatch(source, /new EventSource/);
  assert.match(source, /apiService\.getCeleryWorkers/);
});

test('health panel surfaces runtime environment preflight without secrets', async () => {
  const [source, styles] = await Promise.all([
    readSource('src/components/SystemHealthPanel.jsx'),
    readSource('src/components/SystemHealthPanel.css')
  ]);

  assert.match(source, /runtime_environment/);
  assert.match(source, /runtimePreflight/);
  assert.match(source, /runtime-preflight-card/);
  assert.match(source, /Python/);
  assert.match(source, /PostgreSQL/);
  assert.match(source, /password_configured/);
  assert.match(source, /connection_secret_exposed/);
  assert.doesNotMatch(source, /database\.password|password:\s*runtimePreflight/);
  assert.match(styles, /\.runtime-preflight-card/);
  assert.match(styles, /\.runtime-preflight-grid/);
});

test('labeler keeps the loaded image alive when only switching annotation mode', async () => {
  const source = await readSource('src/components/LabelerTab.jsx');
  const imageChangeBlock = source.match(/if \(isImageChanged\) \{([\s\S]*?)\} else if \(imageRef\.current\?\.complete\) \{/);

  assert.ok(imageChangeBlock);
  assert.match(imageChangeBlock[1], /setImgLoaded\(false\)/);
  assert.match(source, /else if \(imageRef\.current\?\.complete\) \{\s*setImgLoaded\(true\);/);
});

test('status context exposes stable callbacks used by labeler lock effects', async () => {
  const source = await readSource('src/context/StatusContext.jsx');

  assert.match(source, /useCallback/);
  assert.match(source, /useMemo/);
  assert.match(source, /const showToast = useCallback\(/);
  assert.match(source, /const showAlert = useCallback\(/);
  assert.match(source, /const showConfirm = useCallback\(/);
  assert.match(source, /const showPrompt = useCallback\(/);
  assert.match(source, /const contextValue = useMemo\(\(\) => \(\{/);
});

test('labeler lock effect is keyed by stable image id and owned locks only', async () => {
  const source = await readSource('src/components/LabelerTab.jsx');

  assert.match(source, /const selectedImageId = selectedImage\?\.id;/);
  assert.match(source, /const lockRequestRef = useRef\(\{ key: null, promise: null \}\);/);
  assert.match(source, /await getLockPromise\(\);/);
  assert.match(source, /lockAcquiredByThisEffect && activeLockKeyRef\.current === lockKey/);
  assert.match(source, /\}, \[selectedImageId, username, showToast, taskType\]\);/);
  assert.doesNotMatch(source, /\}, \[selectedImage, username, showToast, taskType\]\);/);
});

test('websocket clients share the authenticated URL builder', async () => {
  const [helper, modelTab, collaborationHook, lidarHook] = await Promise.all([
    readSource('src/config/websocket.js'),
    readSource('src/components/ModelTab.jsx'),
    readSource('src/hooks/useWebSocket.js'),
    readSource('src/hooks/useLidarCollaboration.js')
  ]);

  assert.match(helper, /function toWebSocketUrl/);
  assert.match(helper, /runtimeConfig\.apiBaseUrl/);
  assert.match(helper, /normalizedPath === '\/ws'/);
  assert.doesNotMatch(modelTab, /window\.location\.host/);
  assert.doesNotMatch(modelTab, /createAuthenticatedWebSocket\('\/finetune\/status\/ws'\)/);
  assert.match(collaborationHook, /createAuthenticatedWebSocket\('\/ws'\)/);
  assert.match(lidarHook, /createAuthenticatedWebSocket\('\/ws'\)/);
});

test('vite proxies API and websocket routes to the backend', async () => {
  const source = await readSource('vite.config.js');

  assert.match(source, /'\/api':\s*createApiProxy\(apiProxyTarget\)/);
  assert.match(source, /'\/ws':\s*createApiProxy\(apiProxyTarget\)/);
  assert.match(source, /ws:\s*true/);
  assert.match(source, /typeof res\.writeHead !== 'function'/);
});

test('global stylesheet does not carry late broad UI override blocks', async () => {
  const [globalSource, appSource] = await Promise.all([
    readSource('src/index.css'),
    readSource('src/App.css')
  ]);

  assert.doesNotMatch(globalSource, /高级 UI 视觉修饰与美化规范/);
  assert.doesNotMatch(globalSource, /input\[type="range"\]/);
  assert.doesNotMatch(globalSource, /(^|\n)\.input-field\.input-mini\b/);
  assert.doesNotMatch(globalSource, /(^|\n)\.double-bezel-(outer|inner)\s*\{/);
  assert.doesNotMatch(globalSource, /(^|\n)\.tab-select-btn\.active\s*\{/);
  assert.doesNotMatch(appSource, /Light Mode Eye-Care/);
  assert.doesNotMatch(appSource, /PerformanceMode Trade-off/);
});

test('3D lidar annotations use the active label instead of a scene-specific default', async () => {
  const [labelerTab, labelerSidebar, lidarViewer, temporalHook, calibrationHook, presetsConfig] = await Promise.all([
    readSource('src/components/LabelerTab.jsx'),
    readSource('src/components/LabelerSidebar.jsx'),
    readSource('src/components/LidarPoint3DViewer.jsx'),
    readSource('src/hooks/useTemporalExtrapolation.js'),
    readSource('src/hooks/useCalibrationProjection.js'),
    readSource('src/config/lidarAnnotationPresets.js')
  ]);

  assert.match(labelerSidebar, /activeBoxLabel/);
  assert.match(labelerSidebar, /setActiveBoxLabel/);
  assert.match(labelerSidebar, /value=\{activeBoxLabel\}/);
  assert.match(labelerSidebar, /LIDAR_3D_SIZE_PRESETS/);
  assert.match(labelerSidebar, /findLidarPresetKeyBySize/);
  assert.match(labelerTab, /annotationLabel:\s*activeBoxLabel/);
  assert.match(labelerTab, /annotationLabel=\{activeBoxLabel\}/);
  assert.match(labelerTab, /boxSize=\{boxSize\}/);
  assert.match(labelerTab, /setBoxSize=\{setBoxSize\}/);
  assert.match(lidarViewer, /resolvedAnnotationLabel/);
  assert.match(temporalHook, /resolvedAnnotationLabel/);
  assert.match(calibrationHook, /getLidarAnnotationSize/);
  assert.match(presetsConfig, /LIDAR_3D_SIZE_PRESETS/);
  assert.doesNotMatch(lidarViewer, /saveLidarAnnotation\(\s*imageId,\s*["']car["']/);
  assert.doesNotMatch(temporalHook, /saveLidarAnnotation\(\s*targetImg\.id,\s*["']car["']/);
  assert.doesNotMatch(calibrationHook, /car:\s*\{/);
  assert.doesNotMatch(calibrationHook, /pedestrian:\s*\{/);
  assert.doesNotMatch(calibrationHook, /cyclist:\s*\{/);
});

test('point cloud wheel zoom is isolated from modal page scrolling', async () => {
  const [lidarViewer, labelerStyles] = await Promise.all([
    readSource('src/components/LidarPoint3DViewer.jsx'),
    readSource('src/components/LabelerTab.css')
  ]);

  assert.match(lidarViewer, /const pointCloudStageRef = useRef\(null\);/);
  assert.match(lidarViewer, /const wheelListenerOptions = \{ passive: false, capture: true \};/);
  assert.match(lidarViewer, /event\.preventDefault\(\)/);
  assert.match(lidarViewer, /event\.stopPropagation\(\)/);
  assert.match(lidarViewer, /event\.stopImmediatePropagation\?\.\(\)/);
  assert.match(lidarViewer, /pointCloudStage\.addEventListener\('wheel', handlePointCloudWheel, wheelListenerOptions\)/);
  assert.match(lidarViewer, /glCanvas\?\.addEventListener\('wheel', handlePointCloudWheel, wheelListenerOptions\)/);
  assert.doesNotMatch(lidarViewer, /onWheel=\{/);
  assert.match(labelerStyles, /\.pointcloud-modal-backdrop\s*\{[^}]*overscroll-behavior:\s*contain;/s);
  assert.match(labelerStyles, /\.pointcloud-modal-body\s*\{[^}]*overscroll-behavior:\s*contain;/s);
  assert.match(labelerStyles, /\.lidar-point-cloud-stage\s*\{[^}]*overscroll-behavior:\s*none;[^}]*touch-action:\s*none;/s);
  assert.match(labelerStyles, /\.lidar-point-cloud-stage canvas\s*\{[^}]*overscroll-behavior:\s*none;[^}]*touch-action:\s*none;/s);
});

test('processed images are promoted to the selected labeling asset', async () => {
  const [processorTab, app] = await Promise.all([
    readSource('src/components/ProcessorTab.jsx'),
    readSource('src/App.jsx')
  ]);

  assert.match(processorTab, /onImageProcessed\(res\)/);
  assert.match(app, /const handleImageProcessed = \(processedAsset\) => \{/);
  assert.match(app, /processedAsset\?\.processed_image_id/);
  assert.match(app, /setSelectedImage\(\{/);
  assert.match(app, /id:\s*processedAsset\.processed_image_id/);
  assert.match(app, /filename:\s*processedAsset\.processed_filename/);
  assert.match(app, /local_path:\s*processedAsset\.processed_image_path/);
  assert.match(app, /status:\s*'unlabeled'/);
});

test('labeling and training-preparation task copy is centralized for general platform use', async () => {
  const [taskConfig, labelerSidebar, labelerCanvas, labelerTab, modelTab] = await Promise.all([
    readSource('src/config/annotationTasks.js'),
    readSource('src/components/LabelerSidebar.jsx'),
    readSource('src/components/LabelerCanvas.jsx'),
    readSource('src/components/LabelerTab.jsx'),
    readSource('src/components/ModelTab.jsx')
  ]);

  assert.match(taskConfig, /ANNOTATION_TASKS/);
  assert.match(taskConfig, /supportsTrainingPrep/);
  assert.match(taskConfig, /trainingPrepLabel/);
  assert.match(taskConfig, /trainingPrepDescription/);
  assert.doesNotMatch(taskConfig, /supportsFineTune|fineTuneLabel|fineTuneDescription/);
  assert.match(taskConfig, /sample_type/);
  assert.match(taskConfig, /object, defect/);
  assert.match(labelerSidebar, /ANNOTATION_TASKS\.map/);
  assert.match(labelerCanvas, /getAnnotationTaskConfig/);
  assert.match(labelerTab, /ANNOTATION_PROMPT_COPY/);
  assert.match(modelTab, /TRAINING_PREP_TASKS\.map/);
  assert.match(modelTab, /selectedTaskConfig\.trainingPrepDescription/);
  assert.doesNotMatch(labelerSidebar, /placeholder="例如: cat"/);
  assert.doesNotMatch(labelerTab, /例如: dog, face/);
  assert.doesNotMatch(modelTab, /name:\s*'cat'|name:\s*'dog'|如: cat|猫 \(Cat\)|狗 \(Dog\)/);
});

test('model workspace prepares training-data handoff without launching in-platform training', async () => {
  const [modelTab, datasetVersionRegistry, apiService, styles] = await Promise.all([
    readSource('src/components/ModelTab.jsx'),
    readSource('src/components/DatasetVersionRegistry.jsx'),
    readSource('src/services/api.js'),
    readSource('src/components/ModelTab.css')
  ]);
  const datasetVersionSurface = `${modelTab}\n${datasetVersionRegistry}`;

  assert.match(apiService, /getTrainingDataReadiness/);
  assert.match(apiService, /\/integration\/training-preparation\/readiness/);
  assert.doesNotMatch(apiService, /\/finetune\/readiness/);
  assert.doesNotMatch(apiService, /async startFineTune/);
  assert.doesNotMatch(apiService, /\/finetune`/);
  assert.match(apiService, /dataset_version_id/);
  assert.match(apiService, /async getDatasetVersions\(options = \{\}\)/);
  assert.match(apiService, /\/integration\/dataset-versions/);
  assert.match(apiService, /createDatasetVersionFromCurrentDataset/);
  assert.match(apiService, /\/integration\/dataset-versions\/from-current-dataset/);
  assert.match(apiService, /workspace_id:\s*workspaceId \|\| null/);
  assert.match(apiService, /getDatasetVersionTrainingSummary/);
  assert.match(apiService, /\/training-summary/);
  assert.match(apiService, /getDatasetVersionLineageSummary/);
  assert.match(apiService, /\/lineage-summary/);
  assert.match(modelTab, /apiService\.getTrainingDataReadiness/);
  assert.doesNotMatch(modelTab, /apiService\.getFineTuneReadiness/);
  assert.doesNotMatch(modelTab, /apiService\.startFineTune/);
  assert.doesNotMatch(modelTab, /getModelRoles|modelTrainingPresets|fineTunePresets/);
  assert.doesNotMatch(modelTab, /modelPath|backbone|augmentFactor|trainingStatus/);
  assert.doesNotMatch(modelTab, /Epoch|Loss|Train Acc|Val Acc|收敛曲线|模型骨架网络|底座权重路径/);
  assert.match(modelTab, /handlePrepareTrainingHandoff/);
  assert.match(modelTab, /selectedDatasetVersionId/);
  assert.match(modelTab, /apiService\.getDatasetVersions/);
  assert.match(modelTab, /datasetVersionSummary/);
  assert.match(modelTab, /apiService\.getDatasetVersionTrainingSummary/);
  assert.match(modelTab, /datasetVersionLineage/);
  assert.match(modelTab, /apiService\.getDatasetVersionLineageSummary/);
  assert.match(modelTab, /handleCreateDatasetVersionFromCurrentDataset/);
  assert.match(modelTab, /datasetVersionExportFormat/);
  assert.match(modelTab, /<DatasetVersionRegistry/);
  assert.match(datasetVersionSurface, /model-dataset-version-actions/);
  assert.match(datasetVersionSurface, /model-dataset-version-detail/);
  assert.match(datasetVersionSurface, /model-dataset-version-lineage/);
  assert.match(modelTab, /model-readiness-panel/);
  assert.match(datasetVersionSurface, /model-dataset-version-panel/);
  assert.match(modelTab, /training-preparation-workspace/);
  assert.match(modelTab, /prelabel-model-assets/);
  assert.match(modelTab, /apiService\.getModels/);
  assert.match(modelTab, /apiService\.uploadModel/);
  assert.match(modelTab, /readinessReport\?\.ready === false/);
  assert.match(modelTab, /训练数据包可交付/);
  assert.match(modelTab, /确认数据包可交付/);
  assert.match(modelTab, /训练数据包交付检查失败/);
  assert.doesNotMatch(modelTab, /可以启动训练/);
  assert.doesNotMatch(modelTab, /启动标注反哺微调/);
  assert.doesNotMatch(modelTab, /微调实时状态监测/);
  assert.match(modelTab, /训练数据尚未就绪/);
  assert.match(styles, /\.training-preparation-workspace/);
  assert.match(styles, /\.model-readiness-panel/);
  assert.match(styles, /\.model-dataset-version-panel/);
  assert.match(styles, /\.model-dataset-version-lineage/);
  assert.match(styles, /\.prelabel-model-assets/);
});

test('dataset version registry is modular and reusable from training preparation', async () => {
  const [modelTab, registry, styles] = await Promise.all([
    readSource('src/components/ModelTab.jsx'),
    readSource('src/components/DatasetVersionRegistry.jsx'),
    readSource('src/components/ModelTab.css')
  ]);

  assert.match(modelTab, /import DatasetVersionRegistry from '\.\/DatasetVersionRegistry'/);
  assert.match(modelTab, /<DatasetVersionRegistry/);
  assert.doesNotMatch(modelTab, /className="model-dataset-version-panel"/);

  assert.match(registry, /export default function DatasetVersionRegistry/);
  assert.match(registry, /datasetVersionsStatus/);
  assert.match(registry, /loadDatasetVersions/);
  assert.match(registry, /handleCreateDatasetVersionFromCurrentDataset/);
  assert.match(registry, /setSelectedDatasetVersionId/);
  assert.match(registry, /datasetVersionSummary/);
  assert.match(registry, /datasetVersionLineage/);
  assert.match(registry, /model-dataset-version-panel/);
  assert.match(registry, /model-dataset-version-detail/);
  assert.match(registry, /model-dataset-version-lineage/);
  assert.match(registry, /DistributionChips/);
  assert.doesNotMatch(registry, /apiService\.startFineTune|apiService\.getFineTuneReadiness|\/finetune/);

  assert.match(styles, /\.model-dataset-version-panel/);
  assert.match(styles, /\.model-dataset-version-lineage/);
});

test('dataset version registry surfaces export package verification evidence', async () => {
  const [registry, styles] = await Promise.all([
    readSource('src/components/DatasetVersionRegistry.jsx'),
    readSource('src/components/ModelTab.css')
  ]);

  assert.match(registry, /export_artifact\?\.verification/);
  assert.match(registry, /package_verified/);
  assert.match(registry, /数据包验收/);
  assert.match(registry, /验收通过/);
  assert.match(registry, /验收失败/);
  assert.match(registry, /sha256/);
  assert.match(registry, /entry_count/);
  assert.match(registry, /model-dataset-package-verification/);
  assert.match(styles, /\.model-dataset-package-verification/);
  assert.match(styles, /\.model-dataset-package-verification\.is-valid/);
  assert.match(styles, /\.model-dataset-package-verification\.is-invalid/);
});

test('dataset version registry surfaces training handoff manifest evidence', async () => {
  const [registry, styles] = await Promise.all([
    readSource('src/components/DatasetVersionRegistry.jsx'),
    readSource('src/components/ModelTab.css')
  ]);

  assert.match(registry, /handoff_artifact/);
  assert.match(registry, /HandoffManifest/);
  assert.match(registry, /model-dataset-handoff-manifest/);
  assert.match(registry, /handoff\.schema_version/);
  assert.match(registry, /handoff\.filename/);
  assert.match(registry, /handoff\.path/);
  assert.match(registry, /handoff\.purpose/);
  assert.match(registry, /handoff\.platform_role/);
  assert.match(registry, /handoff\.in_platform_training/);
  assert.match(styles, /\.model-dataset-handoff-manifest/);
  assert.match(styles, /\.model-dataset-handoff-manifest\.is-ready/);
  assert.match(styles, /\.model-dataset-handoff-manifest\.is-missing/);
});

test('dataset version lineage exposes workspace, modality, and export provenance', async () => {
  const [registry, styles] = await Promise.all([
    readSource('src/components/DatasetVersionRegistry.jsx'),
    readSource('src/components/ModelTab.css')
  ]);

  assert.match(registry, /来源工作空间/);
  assert.match(registry, /datasetVersionLineage\.source\?\.workspace_id/);
  assert.match(registry, /datasetVersionLineage\.workspace_id/);
  assert.match(registry, /来源模态/);
  assert.match(registry, /datasetVersionLineage\.source\?\.media_type/);
  assert.match(registry, /模态分布/);
  assert.match(
    registry,
    /datasetVersionLineage\.source\?\.modality_distribution\s*\|\|\s*datasetVersionLineage\.summary\?\.modality_distribution/
  );
  assert.match(registry, /导出格式/);
  assert.match(registry, /datasetVersionLineage\.request\?\.export_format/);
  assert.match(registry, /pointcloud:\s*'点云'/);
  assert.match(registry, /table:\s*'表格'/);
  assert.match(registry, /binary:\s*'二进制'/);
  assert.match(styles, /\.model-dataset-version-lineage-context/);
});

test('training preparation scopes dataset versions and freezing by asset workspace', async () => {
  const [modelTab, registry, apiService] = await Promise.all([
    readSource('src/components/ModelTab.jsx'),
    readSource('src/components/DatasetVersionRegistry.jsx'),
    readSource('src/services/api.js')
  ]);

  assert.match(apiService, /async getAssetWorkspaces\(options = \{\}\)/);
  assert.match(modelTab, /const \[datasetWorkspaces, setDatasetWorkspaces\] = useState\(\[\]\);/);
  assert.match(modelTab, /const \[selectedDatasetWorkspaceId, setSelectedDatasetWorkspaceId\] = useState\(''\);/);
  assert.match(modelTab, /apiService\.getAssetWorkspaces\(\{ status: 'active' \}\)/);
  assert.match(
    modelTab,
    /apiService\.getDatasetVersions\(selectedDatasetWorkspaceId\s*\?\s*\{ workspace_id: selectedDatasetWorkspaceId \}\s*:\s*\{\}\)/
  );
  assert.match(
    modelTab,
    /workspaceId \|\| taskType === GENERIC_TRAINING_PREPARATION_TASK[\s\S]*?\? GENERIC_TRAINING_PREPARATION_EXPORT_FORMAT[\s\S]*?: DEFAULT_DATASET_VERSION_EXPORT_FORMAT/
  );
  assert.match(modelTab, /workspaceId:\s*selectedDatasetWorkspaceId/);
  assert.match(modelTab, /if \(selectedDatasetWorkspaceId && !selectedDatasetVersionId\)/);
  assert.match(modelTab, /selectedDatasetWorkspaceId\s*&&\s*!selectedDatasetVersionId/);
  assert.match(
    modelTab,
    /if \(requiresLabelMap && selectedDatasetWorkspaceId && !selectedDatasetVersionId\) \{[\s\S]*?setReadinessStatus\('blocked'\);[\s\S]*?setReadinessError\('工作空间必须先固化为版本，才能执行交付预检。'\);/
  );
  assert.match(modelTab, /datasetWorkspaces=\{datasetWorkspaces\}/);
  assert.match(modelTab, /selectedDatasetWorkspaceId=\{selectedDatasetWorkspaceId\}/);
  assert.match(modelTab, /onDatasetWorkspaceChange=\{handleDatasetWorkspaceChange\}/);

  assert.match(registry, /版本工作空间/);
  assert.match(registry, /aria-label="版本工作空间"/);
  assert.match(registry, /全局数据集版本/);
  assert.match(registry, /datasetWorkspaces\.map/);
  assert.match(registry, /selectedDatasetWorkspaceId/);
  assert.match(registry, /onDatasetWorkspaceChange\(event\.target\.value\)/);
  assert.match(registry, /disabled=\{datasetVersionExportLocked\}/);
  assert.match(registry, /工作空间版本统一使用通用 Manifest/);
});

test('training preparation exposes a modality-neutral generic data contract', async () => {
  const [modelTab, registry, apiService] = await Promise.all([
    readSource('src/components/ModelTab.jsx'),
    readSource('src/components/DatasetVersionRegistry.jsx'),
    readSource('src/services/api.js')
  ]);

  assert.match(
    modelTab,
    /from '\.\.\/config\/trainingPreparationTasks'/
  );
  assert.match(modelTab, /useState\(DEFAULT_TRAINING_PREPARATION_TASK\)/);
  assert.match(
    modelTab,
    /const \[datasetVersionExportFormat, setDatasetVersionExportFormat\] = useState\(\s*GENERIC_TRAINING_PREPARATION_EXPORT_FORMAT\s*\)/
  );
  assert.match(modelTab, /getTrainingPreparationTaskConfig\(taskType\)/);
  assert.match(modelTab, /DEFAULT_ANNOTATION_LABEL/);
  assert.match(modelTab, /name:\s*DEFAULT_ANNOTATION_LABEL/);
  assert.match(modelTab, /selectedTaskConfig\.requiresLabelMap/);
  assert.match(modelTab, /handleTaskTypeChange/);
  assert.match(modelTab, /taskValue === 'generic'/);
  assert.match(
    modelTab,
    /setDatasetVersionExportFormat\(GENERIC_TRAINING_PREPARATION_EXPORT_FORMAT\)/
  );
  assert.match(modelTab, /通用资产标注契约/);
  assert.match(modelTab, /支持音频、文本、文档、点云、表格、图像和视频/);
  assert.match(modelTab, /import TrainingReadinessMetrics from '\.\/TrainingReadinessMetrics'/);
  assert.match(modelTab, /<TrainingReadinessMetrics/);
  assert.match(modelTab, /workspaceId:\s*selectedDatasetWorkspaceId/);

  assert.match(
    apiService,
    /getTrainingDataReadiness\(taskType, labelMap, datasetVersionId = '', workspaceId = ''\)/
  );
  assert.match(apiService, /workspace_id:\s*workspaceId \|\| null/);

  assert.match(registry, /datasetVersionExportLocked/);
  assert.match(registry, /disabled=\{datasetVersionExportLocked\}/);
  assert.match(registry, /通用数据包统一使用 Manifest/);
});

test('visible product surfaces stay scoped to training preparation, not in-platform model training', async () => {
  const [app, assetGallery, dashboardTab, archiveDashboard, apiService] = await Promise.all([
    readSource('src/App.jsx'),
    readSource('src/components/AssetGallery.jsx'),
    readSource('src/components/DashboardTab.jsx'),
    readSource('src/components/ArchiveDashboard.jsx'),
    readSource('src/services/api.js')
  ]);

  const visibleSurface = [app, assetGallery, dashboardTab, archiveDashboard].join('\n');
  assert.match(app, /label: '训练准备'/);
  assert.doesNotMatch(visibleSurface, /反馈微调|快捷微调|异步模型微调|高算力微调|微调资产/);
  assert.doesNotMatch(apiService, /getFineTuneStatus|getFineTuneLogs|getFineTuneRuns|getFineTuneRunDetail/);
  assert.doesNotMatch(apiService, /\/finetune\/(?:status|logs|runs)/);
  assert.doesNotMatch(apiService, /getModelRoles|\/config\/model-roles/);
  assert.doesNotMatch(apiService, /quantizeModel|hotSwapModel|\/models\/(?:quantize|hot-swap)/);
});

test('dashboard workflow actions navigate users across the data-preparation platform', async () => {
  const [app, dashboardTab] = await Promise.all([
    readSource('src/App.jsx'),
    readSource('src/components/DashboardTab.jsx')
  ]);

  assert.match(app, /<DashboardTab[\s\S]*onNavigate=\{setActiveTab\}/);
  assert.match(dashboardTab, /export default function DashboardTab\(\{ showToast, onNavigate \}\)/);
  assert.match(dashboardTab, /handleWorkflowActionClick/);
  assert.match(dashboardTab, /target_tab/);
  assert.match(dashboardTab, /target_section/);
  assert.match(dashboardTab, /cta_label/);
  assert.match(dashboardTab, /dashboard-workflow-action-button/);
});

test('workflow target sections are focused after cross-module navigation', async () => {
  const [
    dashboardTab,
    workflowTargets,
    workflowFocusHook,
    archiveDashboard,
    modelTab,
    datasetVersionRegistry,
    labelerTab,
    assetSidebar,
    crawlerTab,
    appStyles
  ] = await Promise.all([
    readSource('src/components/DashboardTab.jsx'),
    readSource('src/utils/workflowTargets.js'),
    readSource('src/hooks/useWorkflowTargetFocus.js'),
    readSource('src/components/ArchiveDashboard.jsx'),
    readSource('src/components/ModelTab.jsx'),
    readSource('src/components/DatasetVersionRegistry.jsx'),
    readSource('src/components/LabelerTab.jsx'),
    readSource('src/components/AssetSidebar.jsx'),
    readSource('src/components/CrawlerTab.jsx'),
    readSource('src/App.css')
  ]);

  assert.match(workflowTargets, /WORKFLOW_TARGET_STORAGE_KEY\s*=\s*'workflow_next_action_target'/);
  assert.match(workflowTargets, /focusWorkflowTarget/);
  assert.match(workflowTargets, /workflow-target-highlight/);
  assert.match(workflowFocusHook, /useWorkflowTargetFocus/);
  assert.match(workflowFocusHook, /focusWorkflowTarget/);
  assert.match(dashboardTab, /WORKFLOW_TARGET_STORAGE_KEY/);

  assert.match(archiveDashboard, /useWorkflowTargetFocus\('archive'/);
  assert.match(archiveDashboard, /data-workflow-section="storage_integrity"/);
  assert.match(archiveDashboard, /data-workflow-section="storage_hygiene"/);

  assert.match(modelTab, /useWorkflowTargetFocus\('model'/);
  assert.match(modelTab, /data-workflow-section="readiness_report"/);
  assert.match(datasetVersionRegistry, /data-workflow-section="dataset_versions"/);

  assert.match(labelerTab, /useWorkflowTargetFocus\('labeler'/);
  assert.match(labelerTab, /data-workflow-section="asset_annotation"/);
  assert.match(assetSidebar, /data-workflow-section="export_readiness"/);

  assert.match(crawlerTab, /useWorkflowTargetFocus\('crawler'/);
  assert.match(crawlerTab, /data-workflow-section="crawl_jobs"/);

  assert.match(appStyles, /\.workflow-target-highlight/);
});

test('dataset version formats expose the modality-neutral manifest package', async () => {
  const [datasetExports, datasetVersionRegistry] = await Promise.all([
    readSource('src/config/datasetExports.js'),
    readSource('src/components/DatasetVersionRegistry.jsx')
  ]);

  assert.match(datasetExports, /\{\s*key:\s*'manifest',\s*label:\s*'通用 Manifest'\s*\}/);
  assert.match(datasetExports, /DATASET_EXPORT_READINESS_FORMATS\s*=\s*DATASET_EXPORT_FORMATS/);
  assert.match(datasetVersionRegistry, /<DistributionChips distribution=\{datasetVersionSummary\.modality_distribution\}/);
});

test('dataset export panel checks readiness before starting package jobs', async () => {
  const [labelerTab, assetSidebar, apiService, styles] = await Promise.all([
    readSource('src/components/LabelerTab.jsx'),
    readSource('src/components/AssetSidebar.jsx'),
    readSource('src/services/api.js'),
    readSource('src/components/LabelerTab.css')
  ]);

  assert.match(apiService, /getExportReadiness/);
  assert.match(apiService, /\/export-dataset\/readiness/);
  assert.match(apiService, /startExportDataset/);
  assert.match(labelerTab, /apiService\.getExportReadiness/);
  assert.match(labelerTab, /apiService\.startExportDataset/);
  assert.match(labelerTab, /exportReadinessMap/);
  assert.match(assetSidebar, /labeler-export-readiness-panel/);
  assert.match(assetSidebar, /exportReadinessMap/);
  assert.match(assetSidebar, /disabled=\{exportReadinessMap\?\.coco && !exportReadinessMap\.coco\.ready\}/);
  assert.match(styles, /\.labeler-export-readiness-panel/);
  assert.match(styles, /\.labeler-export-readiness-grid/);
});

test('archive dashboard previews cleanup candidates before destructive audit', async () => {
  const [apiService, archiveDashboard, archiveStyles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/ArchiveDashboard.jsx'),
    readSource('src/components/ArchiveDashboard.css')
  ]);

  assert.match(apiService, /getStorageHygienePreview/);
  assert.match(apiService, /\/archive\/storage-hygiene\/preview/);
  assert.match(archiveDashboard, /storageHygienePreview/);
  assert.match(archiveDashboard, /apiService\.getStorageHygienePreview/);
  assert.match(archiveDashboard, /archive-storage-hygiene-preview/);
  assert.match(archiveDashboard, /read_only/);
  assert.match(archiveStyles, /\.archive-storage-hygiene-preview/);
  assert.match(archiveStyles, /\.archive-storage-hygiene-category/);
});

test('labeler AI model defaults are centralized and not sample-weight specific', async () => {
  const [runtimeConfig, roleConfig, aiHook] = await Promise.all([
    readSource('src/config/runtime.js'),
    readSource('src/config/modelRolePresets.js'),
    readSource('src/hooks/useLabelerAIPrediction.js')
  ]);

  assert.match(roleConfig, /DEFAULT_LABELER_AI_MODEL_ROLE/);
  assert.match(roleConfig, /modelPath:\s*''/);
  assert.match(runtimeConfig, /DEFAULT_LABELER_AI_MODEL_ROLE/);
  assert.match(runtimeConfig, /VITE_LABELER_DEFAULT_MODEL_PATH/);
  assert.match(aiHook, /runtimeConfig\.labelerDefaults/);
  assert.doesNotMatch(runtimeConfig, /data\/models\/yolov8n\.onnx/);
  assert.doesNotMatch(aiHook, /data\/models\/yolov8n\.onnx/);
});

test('user-facing detection workflow copy stays framework-neutral', async () => {
  const [
    taskConfig,
    assetSidebar,
    processorCanvas,
    videoTaskPanel,
    crawlerForm
  ] = await Promise.all([
    readSource('src/config/annotationTasks.js'),
    readSource('src/components/AssetSidebar.jsx'),
    readSource('src/components/ProcessorCanvas.jsx'),
    readSource('src/components/VideoTaskPanel.jsx'),
    readSource('src/components/CrawlerForm.jsx')
  ]);

  assert.match(taskConfig, /标准检测训练集/);
  assert.match(taskConfig, /实例分割训练集/);
  assert.match(assetSidebar, /检测数据集（YOLO 格式）/);
  assert.match(videoTaskPanel, /实时融合检测模型/);
  assert.match(processorCanvas, /兼容检测输出格式/);
  assert.match(crawlerForm, /detection_backbone/);
  assert.doesNotMatch(taskConfig, /标准 YOLO 训练集|YOLOv8-seg 结构/);
  assert.doesNotMatch(videoTaskPanel, /实时融合 YOLO 检测模型/);
  assert.doesNotMatch(processorCanvas, /YOLO 目标检测类型/);
  assert.doesNotMatch(crawlerForm, /yolov8n/);
});

test('processing pipeline operator catalog and params are centralized', async () => {
  const [operatorConfig, processorTab, paramBuilder] = await Promise.all([
    readSource('src/config/processingOperators.js'),
    readSource('src/components/ProcessorTab.jsx'),
    readSource('src/components/processor/buildProcessingOperatorParams.js')
  ]);

  assert.match(operatorConfig, /PROCESSING_OPERATOR_GROUPS/);
  assert.match(operatorConfig, /PROCESSING_OPERATORS/);
  assert.match(processorTab, /PROCESSING_OPERATOR_GROUPS\.map/);
  assert.match(processorTab, /getProcessingOperatorLabel/);
  assert.match(processorTab, /buildProcessingOperatorParams/);
  assert.match(paramBuilder, /PROCESSING_OPERATOR_PARAM_BUILDERS/);
  assert.match(paramBuilder, /perspective_transform/);
  assert.doesNotMatch(processorTab, /const typeNames\s*=/);
  assert.doesNotMatch(processorTab, /<option value="mean_filter">/);
  assert.doesNotMatch(processorTab, /if \(activeOperator === 'mean_filter'/);
});

test('generic asset job queue exposes config-driven local execution', async () => {
  const [apiService, jobQueue, appStyles] = await Promise.all([
    readSource('src/services/api.js'),
    readSource('src/components/GenericAssetJobQueue.jsx'),
    readSource('src/App.css')
  ]);

  assert.match(apiService, /executeNextAssetProcessingJob/);
  assert.match(apiService, /\/assets\/processing-jobs\/execute-next/);
  assert.match(apiService, /executeQueuedAssetProcessingJobs/);
  assert.match(apiService, /\/assets\/processing-jobs\/execute-queued/);
  assert.match(jobQueue, /capabilities\?\.local_processing\?\.enabled/);
  assert.match(jobQueue, /localProcessingBatchLimit/);
  assert.match(jobQueue, /localProcessingTimeBudgetSeconds/);
  assert.match(jobQueue, /localProcessingDefaultConcurrency/);
  assert.match(jobQueue, /max_concurrency/);
  assert.match(jobQueue, /handleExecuteNext/);
  assert.match(jobQueue, /handleExecuteQueued/);
  assert.match(jobQueue, /apiService\.executeNextAssetProcessingJob/);
  assert.match(jobQueue, /apiService\.executeQueuedAssetProcessingJobs/);
  assert.match(jobQueue, /executionResult/);
  assert.match(jobQueue, /normalizeExecutionResult/);
  assert.match(jobQueue, /generic-asset-processing-result/);
  assert.match(jobQueue, /processed_count/);
  assert.match(jobQueue, /completed_count/);
  assert.match(jobQueue, /failed_count/);
  assert.match(jobQueue, /STOP_REASON_LABELS/);
  assert.match(jobQueue, /stop_reason/);
  assert.match(jobQueue, /concurrency/);
  assert.match(jobQueue, /并发/);
  assert.match(jobQueue, /elapsed_seconds/);
  assert.match(jobQueue, /达到时间预算/);
  assert.match(jobQueue, /output_asset/);
  assert.match(jobQueue, /output_assets/);
  assert.match(jobQueue, /outputAssets/);
  assert.match(jobQueue, /outputAssets\.length/);
  assert.match(jobQueue, /executionResultItems\.map/);
  assert.match(jobQueue, /buildProcessingMetricRows/);
  assert.match(jobQueue, /generic-asset-processing-quality-metrics/);
  assert.match(appStyles, /\.generic-asset-processing-result/);
  assert.match(appStyles, /\.generic-asset-processing-result-metrics/);
  assert.match(appStyles, /\.generic-asset-processing-result-item/);
  assert.match(appStyles, /\.generic-asset-processing-quality-metrics/);
  assert.match(
    appStyles,
    /\.generic-asset-job-queue-head\s*\{[^}]*display:\s*grid;[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\);/s
  );
  assert.match(
    appStyles,
    /\.generic-asset-job-queue-head button\s*\{[^}]*white-space:\s*nowrap;/s
  );
});
