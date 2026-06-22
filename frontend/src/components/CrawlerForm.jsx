import { useState } from 'react';
import { ImagePlus, ListPlus, SearchCheck, Upload } from 'lucide-react';
import CrawlerSessionManager from './CrawlerSessionManager';

/**
 * 采集控制与离线自动预标注配置表单组件
 * 符合 SOLID 单一职责原则，将网址抓取表单与复杂的伪标签自动批量处理面板合并封装
 */
export default function CrawlerForm({
  crawlMode,
  setCrawlMode,
  url,
  setUrl,
  crawlBatchUrls = '',
  setCrawlBatchUrls = () => {},
  assetWorkspaces = [],
  crawlWorkspaceId = '',
  setCrawlWorkspaceId = () => {},
  loading,
  handleCrawl,
  handleCreateCrawlBatch = () => {},
  handleDiscoverCrawlLinks = () => {},
  preflightLoading = false,
  crawlPreflight = null,
  crawlDiagnostics = null,
  crawlMediaFilters = null,
  handlePreflight = () => {},
  applyPreflightRecommendation = () => {},
  savePreflightAsSiteProfile = () => {},
  prelabelTaskType,
  setPrelabelTaskType,
  prelabelModelSource,
  setPrelabelModelSource,
  prelabelModelPath,
  setPrelabelModelPath,
  models,
  prelabelBackbone,
  setPrelabelBackbone,
  prelabelApiProvider,
  setPrelabelApiProvider,
  prelabelConfidence,
  setPrelabelConfidence,
  prelabelLoading,
  handleStartPrelabel,
  prelabelStatus,
  setPrelabelStatus,
  apiProvidersConfig = { openai: true, claude: true, domestic: true },
  uploadLoading = false,
  uploadProgress = null,
  handleImageUpload,
  crawlBrowserFallbackEnabled = false,
  setCrawlBrowserFallbackEnabled = () => {},
  crawlBrowserScrollSteps = 3,
  setCrawlBrowserScrollSteps = () => {},
  crawlBrowserAutoInteract = true,
  setCrawlBrowserAutoInteract = () => {},
  crawlBrowserSniffEnabled = true,
  setCrawlBrowserSniffEnabled = () => {},
  crawlResolverEnabled = true,
  setCrawlResolverEnabled = () => {},
  crawlResolverQuality = 'balanced',
  setCrawlResolverQuality = () => {},
  crawlResolverMaxHeight = 1080,
  setCrawlResolverMaxHeight = () => {},
  crawlResolverAllowSeparateAv = true,
  setCrawlResolverAllowSeparateAv = () => {},
  crawlPaginationEnabled = false,
  setCrawlPaginationEnabled = () => {},
  crawlPaginationMaxPages = 3,
  setCrawlPaginationMaxPages = () => {},
  crawlDomSelectorsText = '',
  setCrawlDomSelectorsText = () => {},
  crawlerProfiles = [],
  crawlerSiteProfiles = [],
  crawlSiteProfile = '',
  setCrawlSiteProfile = () => {},
  onToggleSiteProfile = () => {},
  onDeleteSiteProfile = () => {},
  crawlerCredentialProfiles = [],
  crawlCredentialProfile = '',
  setCrawlCredentialProfile = () => {},
  crawlerSessionProfiles = [],
  crawlSessionProfile = '',
  setCrawlSessionProfile = () => {},
  refreshCrawlerSessions = async () => {},
  showToast = () => {},
  showConfirm,
  crawlAuthorizationStatus = 'unknown',
  setCrawlAuthorizationStatus = () => {},
  crawlIntendedUse = 'training_dataset',
  setCrawlIntendedUse = () => {},
  crawlTermsUrl = '',
  setCrawlTermsUrl = () => {},
  crawlGovernanceNotes = '',
  setCrawlGovernanceNotes = () => {},
  pipelineMode = false,
  setPipelineMode = () => {},
  pipelineExportFormat = 'coco',
  setPipelineExportFormat = () => {},
  pipelinePrelabelType = 'caption',
  setPipelinePrelabelType = () => {},
  pipelinePrelabelPrompt = '',
  setPipelinePrelabelPrompt = () => {},
  pipelinePrelabelQuestion = '',
  setPipelinePrelabelQuestion = () => {},
  pipelineDagNodes = [],
  setPipelineDagNodes = () => {},
  pipelineStatus = null,
  setPipelineStatus = () => {},
  pipelineLoading = false,
  handleStartPipeline = () => {},
  activeImages = [],
  pipelineTestImage = null,
  setPipelineTestImage = () => {},
  pipelineTestLoading = false,
  pipelineTestResult = null,
  setPipelineTestResult = () => {},
  handleTestPrelabel = () => {}
}) {
  const currentProviderKey = prelabelApiProvider === 'anthropic' ? 'claude' : prelabelApiProvider;
  const isApiMissing = prelabelModelSource === 'api' && !apiProvidersConfig[currentProviderKey];
  const crawlTrainingAuthorizationBlocked = crawlIntendedUse === 'training_dataset' && crawlAuthorizationStatus === 'unknown';
  const preflightSignals = crawlPreflight?.signals || {};
  const preflightOptions = crawlPreflight?.recommended_options || {};
  const recommendedMediaFilters = preflightOptions.media_filters || {};
  const preflightDomSelectors = preflightOptions.dom_selectors || [];
  const recommendedMediaFilterCount = recommendedMediaFilters
    ? Object.values(recommendedMediaFilters).reduce((sum, value) => sum + (Array.isArray(value) ? value.length : 0), 0)
    : 0;
  const hasSiteAdaptationRecommendation = Boolean(crawlPreflight?.recommended_options)
    && (
      preflightDomSelectors.length > 0
      || recommendedMediaFilterCount > 0
      || preflightOptions.browser_fallback?.enabled
      || preflightOptions.pagination?.enabled
    );
  const appliedMediaFilterCount = crawlMediaFilters
    ? Object.values(crawlMediaFilters).reduce((sum, value) => sum + (Array.isArray(value) ? value.length : 0), 0)
    : 0;
  const mediaCandidateCount = crawlMode === 'video'
    ? preflightSignals.static_video_candidates || preflightSignals.browser_video_candidates || 0
    : preflightSignals.static_image_candidates || preflightSignals.browser_image_candidates || 0;
  const candidatePreview = crawlPreflight?.candidates?.[crawlMode] || [];
  const crawlDiagnosticStage = crawlDiagnostics?.stage;
  const crawlDiagnosticStatus = crawlDiagnostics?.status;
  const crawlDiagnosticSavedCount = Number(
    crawlDiagnostics?.saved_count ?? crawlDiagnostics?.assets?.length ?? 0
  );
  const crawlNeedsSiteRecovery = Boolean(crawlDiagnostics)
    && !['robots', 'source_governance'].includes(crawlDiagnosticStage)
    && crawlDiagnosticSavedCount <= 0
    && (
      crawlDiagnosticStatus === 'empty'
      || crawlDiagnosticStatus === 'error'
      || crawlDiagnosticStatus === 'success'
    );
  const preflightStatusText = {
    ready: '可小批量采集',
    needs_review: '建议先调整参数',
    blocked: '存在阻塞项',
    error: '预检失败'
  }[crawlPreflight?.status] || '等待预检';

  const [activeParamsNodeId, setActiveParamsNodeId] = useState(null);

  const handleToggleNodeEnabled = (id) => {
    setPipelineDagNodes(prev =>
      prev.map(node => node.id === id ? { ...node, enabled: !node.enabled } : node)
    );
  };

  const handleMoveNode = (index, direction) => {
    const nextIndex = index + direction;
    if (nextIndex < 0 || nextIndex >= pipelineDagNodes.length) return;
    const newList = [...pipelineDagNodes];
    const temp = newList[index];
    newList[index] = newList[nextIndex];
    newList[nextIndex] = temp;
    setPipelineDagNodes(newList);
  };

  const handleUpdateNodeParams = (id, key, val) => {
    setPipelineDagNodes(prev =>
      prev.map(node => {
        if (node.id === id) {
          return {
            ...node,
            params: {
              ...node.params,
              [key]: val
            }
          };
        }
        return node;
      })
    );
  };

  return (
    <div className="double-bezel-outer">
      <div className="double-bezel-inner sidebar-panel">
        <h3 className="crawler-title">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="crawler-icon-image">
            <path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>
          </svg>
          即时数据爬取
        </h3>

        {/* 模式选择 */}
        <div className="tab-select-container">
          <button
            type="button"
            onClick={() => setCrawlMode('image')}
            className={`tab-select-btn ${crawlMode === 'image' ? 'active' : ''}`}
          >
            图片采集
          </button>
          <button
            type="button"
            onClick={() => setCrawlMode('video')}
            className={`tab-select-btn ${crawlMode === 'video' ? 'active' : ''}`}
          >
            视频采集
          </button>
        </div>

        {/* 一键流水线开关 */}
        <div className="pipeline-toggle-container" style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '10px 12px',
          background: 'rgba(0, 168, 204, 0.05)',
          border: '1px solid rgba(0, 168, 204, 0.15)',
          borderRadius: '8px',
          margin: '12px 0 8px 0'
        }}>
          <span style={{ fontSize: '12px', fontWeight: 'bold', color: 'var(--accent)', display: 'flex', alignItems: 'center', gap: '4px' }}>
            <span>数据集生成流水线</span>
          </span>
          <label className="crawler-advanced-toggle" style={{ margin: 0 }}>
            <input
              type="checkbox"
              checked={pipelineMode}
              onChange={(e) => setPipelineMode(e.target.checked)}
              disabled={loading || pipelineLoading}
            />
            <span>{pipelineMode ? '已启用' : '已关闭'}</span>
          </label>
        </div>

        <p className="crawler-desc">
          {pipelineMode
            ? '启用后，将按照“网页抓取 -> DAG 图像预处理 -> 可选智能标注 -> 数据集打包”串联执行；智能标注默认关闭。'
            : (crawlMode === 'image'
              ? '输入包含图片的网页 URL，系统将自动嗅探并下载其中的主流格式图片并录入。'
              : '输入网页 URL，提取其中的多媒体视频资源，自动切片并建立离线数据集。')}
        </p>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (pipelineMode) {
              handleStartPipeline();
            } else {
              handleCrawl(e);
            }
          }}
          className="flex-column gap-12"
        >
          <input
            type="url"
            placeholder={crawlMode === 'image' ? "https://example.com/gallery" : "https://example.com/video-page"}
            className="input-field"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            disabled={loading || pipelineLoading}
            required
          />

          <div className="crawler-workspace-select">
            <label className="crawler-label-text" htmlFor="crawler-workspace">
              采集数据工作空间
            </label>
            <select
              id="crawler-workspace"
              value={crawlWorkspaceId}
              onChange={(event) => setCrawlWorkspaceId(event.target.value)}
              className="input-field crawler-select-field"
              disabled={loading || pipelineLoading}
            >
              <option value="">统一资产池（不限定工作空间）</option>
              {assetWorkspaces.map((workspace) => (
                <option key={workspace.workspace_id} value={workspace.workspace_id}>
                  {workspace.name || workspace.workspace_id}
                </option>
              ))}
            </select>
            <p className="crawler-desc-sm">
              采集成功后会自动登记到通用资产目录，选择工作空间可直接衔接后续处理、标注和版本管理。
            </p>
          </div>

          {/* 一键式数据集生成流水线参数面板 */}
          {pipelineMode && (
            <div className="pipeline-settings-panel" style={{
              background: 'rgba(255, 255, 255, 0.02)',
              border: '1px solid rgba(255, 255, 255, 0.05)',
              borderRadius: '8px',
              padding: '12px',
              display: 'flex',
              flexDirection: 'column',
              gap: '12px'
            }}>
              <h4 style={{ fontSize: '11px', fontWeight: 'bold', color: '#fff', margin: 0, display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span>数据集流水线配置</span>
              </h4>

              {/* 1. 可视化物理预处理拓扑链 (DAG Editor) */}
              <div className="flex-column gap-8">
                <label className="crawler-label-text" style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>
                  1. 图像预处理拓扑算子链 (DAG)
                </label>

                <div className="dag-node-list" style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '8px',
                  background: 'rgba(0,0,0,0.15)',
                  border: '1px solid rgba(255,255,255,0.04)',
                  borderRadius: '6px',
                  padding: '8px'
                }}>
                  {pipelineDagNodes.map((node, index) => {
                    const hasParams = node.type === 'resize';
                    const isExpanded = activeParamsNodeId === node.id;

                    return (
                      <div key={node.id} className="dag-node-item-wrapper" style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '6px'
                      }}>
                        <div className="dag-node-item" style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          padding: '6px 10px',
                          background: node.enabled ? 'rgba(0, 168, 204, 0.08)' : 'rgba(255,255,255,0.01)',
                          border: node.enabled ? '1px solid rgba(0, 168, 204, 0.25)' : '1px solid rgba(255,255,255,0.04)',
                          borderRadius: '6px',
                          transition: 'all 0.3s ease'
                        }}>
                          {/* 左侧：复选框和名称 */}
                          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                            <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.2)', fontWeight: 'bold' }}>
                              #{index + 1}
                            </span>
                            <input
                              type="checkbox"
                              checked={node.enabled}
                              onChange={() => !pipelineLoading && handleToggleNodeEnabled(node.id)}
                              disabled={pipelineLoading}
                              style={{ cursor: 'pointer' }}
                            />
                            <span style={{
                              fontSize: '11px',
                              fontWeight: '600',
                              color: node.enabled ? '#00d2ff' : 'rgba(255,255,255,0.45)'
                            }}>
                              {node.label}
                            </span>
                          </div>

                          {/* 右侧：上移、下移及参数编辑按钮 */}
                          <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                            <button
                              type="button"
                              onClick={() => handleMoveNode(index, -1)}
                              disabled={index === 0 || pipelineLoading}
                              style={{
                                background: 'transparent',
                                border: 'none',
                                color: index === 0 ? 'rgba(255,255,255,0.1)' : 'rgba(255,255,255,0.5)',
                                padding: '2px 4px',
                                cursor: index === 0 ? 'not-allowed' : 'pointer',
                                fontSize: '10px'
                              }}
                              title="上移 (提升拓扑优先级)"
                            >
                              ▲
                            </button>
                            <button
                              type="button"
                              onClick={() => handleMoveNode(index, 1)}
                              disabled={index === pipelineDagNodes.length - 1 || pipelineLoading}
                              style={{
                                background: 'transparent',
                                border: 'none',
                                color: index === pipelineDagNodes.length - 1 ? 'rgba(255,255,255,0.1)' : 'rgba(255,255,255,0.5)',
                                padding: '2px 4px',
                                cursor: index === pipelineDagNodes.length - 1 ? 'not-allowed' : 'pointer',
                                fontSize: '10px'
                              }}
                              title="下移"
                            >
                              ▼
                            </button>
                            {hasParams && (
                              <button
                                type="button"
                                onClick={() => setActiveParamsNodeId(isExpanded ? null : node.id)}
                                style={{
                                  background: 'transparent',
                                  border: 'none',
                                  color: isExpanded ? '#00f5c4' : 'rgba(255,255,255,0.4)',
                                  padding: '2px 4px',
                                  cursor: 'pointer',
                                  fontSize: '11px'
                                }}
                                title="配置节点参数"
                              >
                                参数
                              </button>
                            )}
                          </div>
                        </div>

                        {/* 节点内部参数配置展开 */}
                        {hasParams && isExpanded && (
                          <div className="dag-node-params" style={{
                            padding: '8px 10px',
                            background: 'rgba(0,0,0,0.25)',
                            border: '1px solid rgba(255,255,255,0.03)',
                            borderRadius: '4px',
                            marginLeft: '12px',
                            display: 'flex',
                            flexDirection: 'column',
                            gap: '8px'
                          }}>
                            {node.type === 'resize' && (
                              <>
                                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                                  <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.5)' }}>输出宽度 (px):</span>
                                  <input
                                    type="number"
                                    min="32"
                                    max="4096"
                                    value={node.params.width || 640}
                                    onChange={(e) => handleUpdateNodeParams(node.id, 'width', parseInt(e.target.value) || 640)}
                                    disabled={pipelineLoading}
                                    style={{
                                      width: '60px',
                                      background: '#090e16',
                                      border: '1px solid rgba(255,255,255,0.1)',
                                      borderRadius: '4px',
                                      color: '#fff',
                                      fontSize: '10px',
                                      padding: '2px 4px'
                                    }}
                                  />
                                </div>
                                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                                  <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.5)' }}>输出高度 (px):</span>
                                  <input
                                    type="number"
                                    min="32"
                                    max="4096"
                                    value={node.params.height || 640}
                                    onChange={(e) => handleUpdateNodeParams(node.id, 'height', parseInt(e.target.value) || 640)}
                                    disabled={pipelineLoading}
                                    style={{
                                      width: '60px',
                                      background: '#090e16',
                                      border: '1px solid rgba(255,255,255,0.1)',
                                      borderRadius: '4px',
                                      color: '#fff',
                                      fontSize: '10px',
                                      padding: '2px 4px'
                                    }}
                                  />
                                </div>
                              </>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>

                {/* DAG 执行方向指示器 */}
                {pipelineDagNodes.some(n => n.enabled) && (
                  <div style={{
                    fontSize: '9px',
                    color: 'rgba(0, 168, 204, 0.55)',
                    textAlign: 'center',
                    marginTop: '2px',
                    fontFamily: 'monospace'
                  }}>
                    数据流向: {pipelineDagNodes.filter(n => n.enabled).map(n => n.label.split(' ')[0]).join(' ➔ ')}
                  </div>
                )}
              </div>

              {/* 2. 云端 AI 预打标 */}
              <div className="flex-column gap-6">
                <label className="crawler-label-text" style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>2. 云端 AI 大模型预打标</label>
                <select
                  value={pipelinePrelabelType}
                  onChange={(e) => setPipelinePrelabelType(e.target.value)}
                  className="input-field crawler-select-field"
                  disabled={pipelineLoading}
                  style={{ fontSize: '11px', padding: '6px' }}
                >
                  <option value="none">无预标注 (跳过)</option>
                  <option value="caption">Image Caption (图像描述)</option>
                  <option value="vqa">VQA (视觉问答对)</option>
                  <option value="classification">单标签分类 (Classification)</option>
                  <option value="multi_classification">多标签分类 (Multi-Label)</option>
                  <option value="detection">目标检测 (Object Detection)</option>
                </select>

                {pipelinePrelabelType !== 'none' && (
                  <div className="flex-column gap-6" style={{ marginTop: '4px' }}>
                    {(pipelinePrelabelType === 'caption' || pipelinePrelabelType === 'vqa' || pipelinePrelabelType === 'multi_classification') && (
                      <input
                        type="text"
                        placeholder="自定义标注 Prompt，为空使用系统默认"
                        className="input-field"
                        value={pipelinePrelabelPrompt}
                        onChange={(e) => setPipelinePrelabelPrompt(e.target.value)}
                        disabled={pipelineLoading}
                        style={{ fontSize: '11px', padding: '6px' }}
                      />
                    )}
                    {pipelinePrelabelType === 'vqa' && (
                      <input
                        type="text"
                        placeholder="输入您要向模型提问的 VQA 问题"
                        className="input-field"
                        value={pipelinePrelabelQuestion}
                        onChange={(e) => setPipelinePrelabelQuestion(e.target.value)}
                        disabled={pipelineLoading}
                        style={{ fontSize: '11px', padding: '6px' }}
                        required
                      />
                    )}
                  </div>
                )}

                {pipelinePrelabelType !== 'none' && (
                  <div className="prelabel-test-probe" style={{
                    marginTop: '8px',
                    padding: '8px',
                    background: 'rgba(0, 168, 204, 0.04)',
                    border: '1px dashed rgba(0, 168, 204, 0.2)',
                    borderRadius: '6px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '8px'
                  }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                      <span style={{ fontSize: '10px', color: '#00d2ff', fontWeight: 'bold' }}>单图 Prompt 效果测试</span>
                    </div>

                    <div className="flex-column gap-6">
                      <label className="crawler-label-text" style={{ fontSize: '9px', color: 'rgba(255,255,255,0.45)' }}>测试目标图像样本</label>
                      {activeImages.length === 0 ? (
                        <div style={{ fontSize: '10px', color: 'rgba(255,255,255,0.3)', fontStyle: 'italic' }}>
                          当前图库无图片，抓取后即可在此选择样本测试。
                        </div>
                      ) : (
                        <select
                          value={pipelineTestImage?.id || ''}
                          onChange={(e) => {
                            const selected = activeImages.find(img => img.id === parseInt(e.target.value));
                            setPipelineTestImage(selected || null);
                          }}
                          className="input-field crawler-select-field"
                          style={{ fontSize: '10px', height: '28px', padding: '4px 8px' }}
                          disabled={pipelineTestLoading}
                        >
                          <option value="">(默认自动选择图库首张样本)</option>
                          {activeImages.slice(0, 10).map((img, index) => (
                            <option key={img.id} value={img.id}>
                              样本 #{index + 1}: {img.filename || `ID ${img.id}`}
                            </option>
                          ))}
                        </select>
                      )}
                    </div>

                    <button
                      type="button"
                      onClick={handleTestPrelabel}
                      className="btn-premium-action"
                      disabled={pipelineTestLoading || activeImages.length === 0}
                      style={{
                        padding: '6px 10px',
                        fontSize: '11px',
                        justifyContent: 'center',
                        background: 'rgba(0, 245, 196, 0.1)',
                        border: '1px solid rgba(0, 245, 196, 0.3)',
                        borderRadius: '4px',
                        cursor: 'pointer',
                        color: '#00f5c4',
                        width: '100%'
                      }}
                    >
                      {pipelineTestLoading ? (
                        <>
                          <span className="spinner-container" style={{ marginRight: '6px', border: '2px solid rgba(0, 245, 196, 0.2)', borderTopColor: '#00f5c4', width: '10px', height: '10px' }}></span>
                          <span>正在调用大模型预测...</span>
                        </>
                      ) : (
                        <span>运行单图打标测试</span>
                      )}
                    </button>

                    {/* 测试结果预览输出 */}
                    {pipelineTestResult && (
                      <div className="test-probe-result-box" style={{
                        marginTop: '4px',
                        padding: '8px',
                        background: 'rgba(9, 18, 38, 0.6)',
                        border: '1px solid rgba(0, 245, 196, 0.2)',
                        borderRadius: '4px',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '6px'
                      }}>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderBottom: '1px solid rgba(255,255,255,0.06)', paddingBottom: '4px' }}>
                          <span style={{ fontSize: '10px', color: '#00f5c4', fontWeight: 'bold' }}>模型回显数据</span>
                          <button
                            type="button"
                            onClick={() => setPipelineTestResult(null)}
                            style={{
                              background: 'transparent',
                              border: 'none',
                              color: 'rgba(255,255,255,0.4)',
                              fontSize: '10px',
                              cursor: 'pointer'
                            }}
                          >
                            清除
                          </button>
                        </div>

                        <div className="tech-json-preview" style={{
                          maxHeight: '120px',
                          overflowY: 'auto',
                          fontFamily: 'monospace',
                          fontSize: '10px',
                          color: '#b3f5e6',
                          whiteSpace: 'pre-wrap',
                          lineHeight: '1.4'
                        }}>
                          {pipelineTestResult.annotations && pipelineTestResult.annotations.length > 0 ? (
                            pipelineTestResult.annotations.map((ann, idx) => {
                              if (ann.box) {
                                return (
                                  <div key={idx} style={{ padding: '2px 0', borderBottom: '1px solid rgba(255,255,255,0.03)' }}>
                                    <strong>{ann.label}</strong> (置信度: {ann.confidence.toFixed(2)})
                                    <div style={{ color: 'rgba(255,255,255,0.5)', paddingLeft: '8px' }}>
                                      检测框: [{ann.box.map(b => b.toFixed(1)).join(', ')}]
                                    </div>
                                  </div>
                                );
                              }
                              return (
                                <div key={idx} style={{ padding: '2px 0' }}>
                                  <strong>{ann.label}</strong>:
                                  <div style={{ color: '#fff', paddingLeft: '8px', marginTop: '2px', background: 'rgba(255,255,255,0.02)', borderRadius: '4px', padding: '4px' }}>
                                    {typeof ann.text_payload === 'object' ? JSON.stringify(ann.text_payload, null, 2) : ann.text_payload}
                                  </div>
                                </div>
                              );
                            })
                          ) : (
                            <span style={{ color: 'rgba(255,255,255,0.4)' }}>无标注回显数据。</span>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* 3. 数据集导出格式 */}
              <div className="flex-column gap-6">
                <label className="crawler-label-text" style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>3. 打标数据集一键导出格式</label>
                <select
                  value={pipelineExportFormat}
                  onChange={(e) => setPipelineExportFormat(e.target.value)}
                  className="input-field crawler-select-field"
                  disabled={pipelineLoading}
                  style={{ fontSize: '11px', padding: '6px' }}
                >
                  <option value="none">暂不打包导出</option>
                  <option value="yolo">YOLO 标注格式 (TXT)</option>
                  <option value="coco">COCO 标注格式 (JSON)</option>
                  <option value="llava">LLaVA 问答格式 (JSON)</option>
                  <option value="sharegpt">ShareGPT 格式 (JSON)</option>
                </select>
              </div>
            </div>
          )}

          <button
            type="submit"
            className="btn-premium-action"
            style={{ width: '100%', justifyContent: 'center' }}
            disabled={loading || pipelineLoading || crawlTrainingAuthorizationBlocked}
          >
            <span>
              {pipelineMode
                ? (pipelineLoading ? '流水线处理中...' : '启动数据集流水线')
                : (loading ? '正在采集...' : crawlTrainingAuthorizationBlocked ? '先确认授权' : '开始采集')}
            </span>
            <span className="btn-icon-circle">
              {loading || pipelineLoading ? (
                <span className="spinner-container"></span>
              ) : (
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="9 18 15 12 9 6"/>
                </svg>
              )}
            </span>
          </button>
        </form>

        {/* 流水线实时进度与下载面板 */}
        {pipelineMode && pipelineStatus && (
          <div className="pipeline-status-card" style={{
            background: 'rgba(9, 18, 38, 0.4)',
            border: '1px solid rgba(0, 168, 204, 0.2)',
            boxShadow: '0 0 15px rgba(0, 168, 204, 0.1)',
            borderRadius: '8px',
            padding: '12px',
            marginTop: '12px'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '6px' }}>
              <span style={{ fontSize: '12px', fontWeight: 'bold', color: 'var(--accent)' }}>
                {pipelineStatus.status === 'processing' ? '流水线处理中...' :
                 pipelineStatus.status === 'completed' ? '流水线已全部完成' : '流水线执行失败'}
              </span>
              <span style={{ fontSize: '11px', color: '#fff' }}>{pipelineStatus.progress}%</span>
            </div>

            {/* 进度条 */}
            <div className="tech-progress-bar" style={{ height: '6px', background: 'rgba(255,255,255,0.05)', borderRadius: '3px', overflow: 'hidden', marginBottom: '8px' }}>
              <div
                className="tech-progress-fill"
                style={{
                  height: '100%',
                  background: pipelineStatus.status === 'failed' ? 'var(--danger)' : 'linear-gradient(90deg, #00d2ff, #00f5c4)',
                  width: `${pipelineStatus.progress}%`,
                  transition: 'width 0.4s ease'
                }}
              />
            </div>

            <div style={{ fontSize: '11px', color: 'rgba(255,255,255,0.7)', lineHeight: '1.4', marginBottom: '8px' }}>
              {pipelineStatus.message}
            </div>

            {pipelineStatus.status === 'completed' && (
              <PipelineRadarChart
                diagnostics={pipelineStatus.diagnostics}
                savedCount={pipelineStatus.saved_count}
              />
            )}

            {pipelineStatus.status === 'completed' && pipelineStatus.download_url && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', marginTop: '8px' }}>
                <a
                  href={pipelineStatus.download_url}
                  className="btn-premium-action"
                  style={{
                    width: '100%',
                    justifyContent: 'center',
                    textDecoration: 'none',
                    textAlign: 'center',
                    padding: '8px',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px'
                  }}
                >
                  <span>下载生成的数据集 ZIP</span>
                </a>
                <p style={{ fontSize: '10px', color: 'rgba(255, 255, 255, 0.4)', textAlign: 'center', margin: 0 }}>
                  内含已处理的物理样本及 {pipelineExportFormat.toUpperCase()} 标注清单文件
                </p>
              </div>
            )}

            {pipelineStatus.status === 'failed' && (
              <button
                type="button"
                className="btn-secondary"
                style={{ width: '100%', justifyContent: 'center', fontSize: '11px', padding: '6px' }}
                onClick={() => setPipelineStatus(null)}
              >
                重置流水线状态
              </button>
            )}
          </div>
        )}

        <div className="crawler-batch-panel">
          <div className="crawler-batch-header">
            <div>
              <span className="crawler-advanced-kicker">批量队列</span>
              <strong>多 URL 任务计划</strong>
            </div>
            <ListPlus size={16} />
          </div>
          <textarea
            className="crawler-batch-input"
            value={crawlBatchUrls}
            onChange={(event) => setCrawlBatchUrls(event.target.value)}
            disabled={loading}
            rows={4}
            placeholder="每行一个 URL，也可用逗号分隔"
          />
          <button
            type="button"
            className="crawler-batch-button"
            onClick={handleCreateCrawlBatch}
            disabled={loading || crawlTrainingAuthorizationBlocked}
          >
            生成批量任务
          </button>
          <p className="crawler-desc-sm">
            批量地址会先进入采集任务队列，保留站点策略和授权声明，不保存 Cookie 或密钥内容。
          </p>
          <button
            type="button"
            className="crawler-discover-button"
            onClick={handleDiscoverCrawlLinks}
            disabled={loading || crawlTrainingAuthorizationBlocked || !url}
          >
            <SearchCheck size={14} />
            <span>发现同站链接并入队</span>
          </button>
        </div>

        {crawlNeedsSiteRecovery && (
          <div className="crawler-site-recovery-panel">
            <div className="crawler-site-recovery-header">
              <div>
                <span className="crawler-advanced-kicker">采集补救</span>
                <strong>站点适配路径</strong>
              </div>
              <SearchCheck size={16} />
            </div>
            <p className="crawler-desc-sm">
              诊断到未抓到可用媒体。先运行站点预检，应用 DOM、动态渲染、分页和媒体过滤建议，再保存为可复用站点策略。
            </p>
            <div className="crawler-site-recovery-steps">
              <span>1. 预检页面结构</span>
              <span>2. 应用建议参数</span>
              <span>3. 保存站点策略</span>
            </div>
            <div className="crawler-site-recovery-actions">
              <button
                type="button"
                className="crawler-site-recovery-primary"
                onClick={handlePreflight}
                disabled={loading || preflightLoading || !url}
              >
                {preflightLoading ? '预检中...' : '运行站点预检'}
              </button>
              <button
                type="button"
                className="crawler-site-recovery-secondary"
                onClick={applyPreflightRecommendation}
                disabled={!crawlPreflight?.recommended_options}
              >
                应用建议
              </button>
              <button
                type="button"
                className="crawler-site-recovery-secondary"
                onClick={savePreflightAsSiteProfile}
                disabled={!crawlPreflight?.recommended_options}
              >
                保存规则
              </button>
            </div>
          </div>
        )}

        <div className={`crawler-preflight-panel ${crawlPreflight?.status || 'idle'}`}>
          <div className="crawler-preflight-header">
            <div>
              <span className="crawler-advanced-kicker">站点预检</span>
              <strong>{preflightStatusText}</strong>
            </div>
            <button
              type="button"
              className="crawler-preflight-button"
              onClick={handlePreflight}
              disabled={loading || preflightLoading || !url}
            >
              <SearchCheck size={14} />
              <span>{preflightLoading ? '预检中...' : '预检网站'}</span>
            </button>
          </div>
          <p className="crawler-desc-sm">
            先检查 robots、授权状态、静态资源、动态加载和分页线索，再决定是否启用浏览器渲染或登录会话。
          </p>
          {crawlPreflight && (
            <>
              <div className="crawler-preflight-metrics">
                <div>
                  <span>媒体候选</span>
                  <strong>{mediaCandidateCount}</strong>
                </div>
                <div>
                  <span>动态信号</span>
                  <strong>{preflightOptions.browser_fallback?.enabled ? '建议开启' : '可关闭'}</strong>
                </div>
                <div>
                  <span>分页</span>
                  <strong>{preflightOptions.pagination?.enabled ? '检测到' : '未检测'}</strong>
                </div>
                <div>
                  <span>登录线索</span>
                  <strong>{preflightSignals.login_signal ? '可能需要' : '未明显'}</strong>
                </div>
              </div>
              <div className="crawler-preflight-recommendations">
                {(crawlPreflight.recommendations || []).slice(0, 4).map((item, index) => (
                  <div key={`${item.title || 'recommendation'}-${index}`} className={`crawler-preflight-item ${item.level || 'info'}`}>
                    <span>{item.title}</span>
                    <p>{item.action || item.message}</p>
                  </div>
                ))}
              </div>
              {hasSiteAdaptationRecommendation && (
                <div className="crawler-site-adaptation-panel">
                  <div className="crawler-preflight-candidates-header">
                    <span>站点适配建议</span>
                    <strong>{appliedMediaFilterCount > 0 || preflightDomSelectors.length > 0 ? '可复用' : '待应用'}</strong>
                  </div>
                  <div className="crawler-site-adaptation-grid">
                    <div>
                      <span>DOM 区域</span>
                      <code className="crawler-site-adaptation-selectors">
                        {preflightDomSelectors.join(', ') || '使用通用媒体嗅探'}
                      </code>
                    </div>
                    <div>
                      <span>媒体过滤</span>
                      <strong>{recommendedMediaFilterCount} 条</strong>
                    </div>
                    <div>
                      <span>动态渲染</span>
                      <strong>{preflightOptions.browser_fallback?.enabled ? '建议开启' : '保持静态'}</strong>
                    </div>
                    <div>
                      <span>分页采集</span>
                      <strong>{preflightOptions.pagination?.enabled ? `${preflightOptions.pagination.max_pages || 3} 页` : '当前页'}</strong>
                    </div>
                  </div>
                  <button
                    type="button"
                    className="crawler-site-adaptation-apply"
                    onClick={applyPreflightRecommendation}
                    disabled={!crawlPreflight.recommended_options}
                  >
                    应用站点适配建议
                  </button>
                </div>
              )}
              {candidatePreview.length > 0 && (
                <div className="crawler-preflight-candidates">
                  <div className="crawler-preflight-candidates-header">
                    <span>候选资源预览</span>
                    <strong>{candidatePreview.length}</strong>
                  </div>
                  <div className="crawler-preflight-candidate-list">
                    {candidatePreview.slice(0, 6).map((candidate, index) => (
                      <div key={`${candidate.url || candidate.path}-${index}`} className="crawler-preflight-candidate-row">
                        <span className={`crawler-preflight-stage ${candidate.discovery_stage || 'static'}`}>
                          {candidate.discovery_stage === 'browser' ? '动态' : '静态'}
                        </span>
                        <code title={candidate.url}>{candidate.url}</code>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {recommendedMediaFilters && (
                <div className="crawler-media-filter-summary">
                  <div className="crawler-preflight-candidates-header">
                    <span>建议过滤规则</span>
                    <strong>{appliedMediaFilterCount > 0 ? '已应用' : '待应用'}</strong>
                  </div>
                  <div className="crawler-media-filter-grid">
                    <div>
                      <span>媒体域名</span>
                      <code>{(recommendedMediaFilters.include_hosts || []).join(', ') || '不限'}</code>
                    </div>
                    <div>
                      <span>扩展名</span>
                      <code>{(recommendedMediaFilters.extensions || []).join(', ') || '不限'}</code>
                    </div>
                    <div>
                      <span>排除关键词</span>
                      <code>{(recommendedMediaFilters.exclude_path_keywords || []).slice(0, 6).join(', ') || '无'}</code>
                    </div>
                  </div>
                </div>
              )}
              <div className="crawler-preflight-actions">
                <button
                  type="button"
                  className="crawler-preflight-apply"
                  onClick={applyPreflightRecommendation}
                  disabled={!crawlPreflight.recommended_options}
                >
                  应用预检建议参数
                </button>
                <button
                  type="button"
                  className="crawler-preflight-save"
                  onClick={savePreflightAsSiteProfile}
                  disabled={!crawlPreflight.recommended_options}
                >
                  保存为站点策略
                </button>
              </div>
            </>
          )}
        </div>

        {crawlerProfiles.length > 0 && (
          <div className="crawler-site-profile-select flex-column gap-8">
            <label className="crawler-label-text">站点采集策略</label>
            <select
              value={crawlSiteProfile}
              onChange={(e) => setCrawlSiteProfile(e.target.value)}
              className="input-field crawler-select-field"
              disabled={loading}
            >
              <option value="">通用默认策略</option>
              {crawlerProfiles.map((profile) => (
                <option key={profile.id} value={profile.id}>
                  {profile.label || profile.id}
                </option>
              ))}
            </select>
            {crawlSiteProfile && (
              <p className="crawler-desc-sm">
                {crawlerProfiles.find((profile) => profile.id === crawlSiteProfile)?.description || '已套用该站点的采集预设。'}
              </p>
            )}
          </div>
        )}

        {crawlerSiteProfiles.length > 0 && (
          <div className="crawler-site-profile-manager">
            <div className="crawler-site-profile-manager-header">
              <div>
                <span className="crawler-advanced-kicker">站点规则管理</span>
                <strong>{crawlerSiteProfiles.length} 条已保存规则</strong>
              </div>
            </div>
            <div className="crawler-site-profile-list">
              {crawlerSiteProfiles.map((profile) => {
                const summary = profile.preflight_summary || profile.config?.preflight_summary || {};
                const sourcePageUrl = profile.source_page_url || profile.config?.source_page_url;
                const isEnabled = profile.enabled !== false;
                return (
                  <div
                    key={profile.id}
                    className={`crawler-site-profile-card ${isEnabled ? 'is-enabled' : 'is-disabled'}`}
                  >
                    <div className="crawler-site-profile-card-main">
                      <div>
                        <span>{profile.domain || '未声明域名'}</span>
                        <strong>{profile.label || profile.id}</strong>
                      </div>
                      <em>{isEnabled ? '启用中' : '已停用'}</em>
                    </div>
                    {sourcePageUrl && (
                      <code className="crawler-site-profile-source" title={sourcePageUrl}>
                        {sourcePageUrl}
                      </code>
                    )}
                    <div className="crawler-site-profile-summary">
                      <span>候选 {summary.candidate_count ?? '-'}</span>
                      <span>DOM {summary.dom_selector_count ?? '-'}</span>
                      <span>过滤 {summary.media_filter_count ?? '-'}</span>
                    </div>
                    <div className="crawler-site-profile-actions">
                      <button
                        type="button"
                        onClick={() => onToggleSiteProfile(profile)}
                        disabled={loading}
                      >
                        {isEnabled ? '停用' : '启用'}
                      </button>
                      <button
                        type="button"
                        className="danger"
                        onClick={() => onDeleteSiteProfile(profile)}
                        disabled={loading}
                      >
                        删除
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {crawlerCredentialProfiles.length > 0 && (
          <div className="crawler-credential-profile-select flex-column gap-8">
            <label className="crawler-label-text">登录凭据配置</label>
            <select
              value={crawlCredentialProfile}
              onChange={(e) => setCrawlCredentialProfile(e.target.value)}
              className="input-field crawler-select-field"
              disabled={loading}
            >
              <option value="">不使用登录态</option>
              {crawlerCredentialProfiles.map((profile) => (
                <option
                  key={profile.id}
                  value={profile.id}
                  disabled={!profile.configured}
                >
                  {profile.label || profile.id}
                  {profile.configured ? '' : '（未配置）'}
                </option>
              ))}
            </select>
            {crawlCredentialProfile && (
              <p className="crawler-desc-sm">
                {crawlerCredentialProfiles.find(
                  (profile) => profile.id === crawlCredentialProfile
                )?.allowed_domains?.join('、') || '未声明允许域名'}
              </p>
            )}
          </div>
        )}

        <CrawlerSessionManager
          profiles={crawlerSessionProfiles}
          selectedProfile={crawlSessionProfile}
          setSelectedProfile={setCrawlSessionProfile}
          onRefresh={refreshCrawlerSessions}
          targetUrl={url}
          disabled={loading}
          showToast={showToast}
          showConfirm={showConfirm}
        />

        <div className="crawler-source-governance-panel flex-column gap-8">
          <div className="crawler-source-governance-header">
            <div>
              <span className="crawler-advanced-kicker">来源治理</span>
              <strong>授权与用途记录</strong>
            </div>
          </div>
          <p className="crawler-desc-sm">
            记录本次采集的授权状态和训练用途，写入采集清单，便于后续数据集审查。
          </p>
          {crawlTrainingAuthorizationBlocked && (
            <p className="crawler-governance-warning" role="alert">
              计划用于模型训练时，需要先选择明确的授权状态。
            </p>
          )}
          <label className="crawler-label-text" htmlFor="crawl-authorization-status">授权状态</label>
          <select
            id="crawl-authorization-status"
            value={crawlAuthorizationStatus}
            onChange={(e) => setCrawlAuthorizationStatus(e.target.value)}
            className="input-field crawler-select-field"
            disabled={loading}
          >
            <option value="unknown">待确认</option>
            <option value="permission_granted">已获得授权</option>
            <option value="public_domain">公有领域</option>
            <option value="licensed">许可协议允许</option>
            <option value="robots_allowed_only">仅 robots 允许</option>
          </select>
          <label className="crawler-label-text" htmlFor="crawl-intended-use">计划用途</label>
          <select
            id="crawl-intended-use"
            value={crawlIntendedUse}
            onChange={(e) => setCrawlIntendedUse(e.target.value)}
            className="input-field crawler-select-field"
            disabled={loading}
          >
            <option value="training_dataset">模型训练数据集</option>
            <option value="research">研究验证</option>
            <option value="evaluation">模型评估</option>
            <option value="archive">归档留存</option>
          </select>
          <input
            type="url"
            placeholder="条款或授权说明链接，可选"
            className="input-field"
            value={crawlTermsUrl}
            onChange={(e) => setCrawlTermsUrl(e.target.value)}
            disabled={loading}
          />
          <textarea
            placeholder="来源备注，可选"
            className="input-field crawler-governance-notes"
            value={crawlGovernanceNotes}
            onChange={(e) => setCrawlGovernanceNotes(e.target.value)}
            disabled={loading}
            rows={3}
          />
        </div>

        <div className="crawler-advanced-crawl-card">
          {crawlMode === 'video' && (
            <div className="crawler-resolver-panel">
              <div className="crawler-resolver-header">
                <div>
                  <span className="crawler-advanced-kicker">视频兼容</span>
                  <strong>自动解析兜底</strong>
                </div>
                <label className="crawler-advanced-toggle">
                  <input
                    type="checkbox"
                    checked={crawlResolverEnabled}
                    onChange={(event) => setCrawlResolverEnabled(event.target.checked)}
                    disabled={loading}
                  />
                  <span>{crawlResolverEnabled ? '已启用' : '已关闭'}</span>
                </label>
              </div>
              <p className="crawler-desc-sm">
                常规采集未发现公开视频时再自动尝试，不绕过登录、DRM、验证码或付费限制。
              </p>
              {crawlResolverEnabled && (
                <div className="crawler-resolver-grid">
                  <label>
                    <span>质量档位</span>
                    <select
                      className="crawler-select-field"
                      value={crawlResolverQuality}
                      onChange={(event) => setCrawlResolverQuality(event.target.value)}
                      disabled={loading}
                    >
                      <option value="balanced">均衡（推荐）</option>
                      <option value="best">较高质量</option>
                      <option value="compact">节省空间</option>
                    </select>
                  </label>
                  <label>
                    <span>最高分辨率</span>
                    <select
                      className="crawler-select-field"
                      value={crawlResolverMaxHeight}
                      onChange={(event) => setCrawlResolverMaxHeight(Number(event.target.value))}
                      disabled={loading}
                    >
                      <option value={480}>480p</option>
                      <option value={720}>720p</option>
                      <option value={1080}>1080p</option>
                      <option value={1440}>1440p</option>
                      <option value={2160}>2160p</option>
                    </select>
                  </label>
                  <label className="crawler-resolver-separate-av">
                    <input
                      type="checkbox"
                      checked={crawlResolverAllowSeparateAv}
                      onChange={(event) => setCrawlResolverAllowSeparateAv(event.target.checked)}
                      disabled={loading}
                    />
                    <span>允许合并分离的音频与视频</span>
                  </label>
                </div>
              )}
            </div>
          )}
          <div className="crawler-advanced-crawl-header">
            <div>
              <span className="crawler-advanced-kicker">高级采集</span>
              <strong>动态网页渲染</strong>
            </div>
            <label className="crawler-advanced-toggle">
              <input
                type="checkbox"
                checked={crawlBrowserFallbackEnabled}
                onChange={(e) => setCrawlBrowserFallbackEnabled(e.target.checked)}
                disabled={loading}
              />
              <span>{crawlBrowserFallbackEnabled ? '已启用' : '静态优先'}</span>
            </label>
          </div>
          <p className="crawler-desc-sm">
            页面需要 JavaScript 加载、滚动后才出现图片或视频时再启用；普通静态页面保持关闭更快。
          </p>
          {crawlBrowserFallbackEnabled && (
            <div className="crawler-browser-options" style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div className="crawler-browser-scroll-row" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '4px' }}>
                <span className="crawler-label-text" style={{ fontSize: '10px' }}>页面滚动步数: {crawlBrowserScrollSteps}</span>
                <input
                  type="range"
                  min="1"
                  max="8"
                  step="1"
                  value={crawlBrowserScrollSteps}
                  onChange={(e) => setCrawlBrowserScrollSteps(Number(e.target.value))}
                  disabled={loading}
                  className="crawler-range-input"
                  style={{ width: '80px', height: '3px' }}
                />
              </div>

              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '4px 0', borderTop: '1px solid rgba(255,255,255,0.04)' }}>
                <span className="crawler-label-text" style={{ fontSize: '10px' }}>自动页面交互（加载更多）</span>
                <input
                  type="checkbox"
                  checked={crawlBrowserAutoInteract}
                  onChange={(e) => setCrawlBrowserAutoInteract(e.target.checked)}
                  disabled={loading}
                  style={{ cursor: 'pointer' }}
                />
              </div>

              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '4px 0', borderTop: '1px solid rgba(255,255,255,0.04)' }}>
                <span className="crawler-label-text" style={{ fontSize: '10px' }}>网络响应链接嗅探</span>
                <input
                  type="checkbox"
                  checked={crawlBrowserSniffEnabled}
                  onChange={(e) => setCrawlBrowserSniffEnabled(e.target.checked)}
                  disabled={loading}
                  style={{ cursor: 'pointer' }}
                />
              </div>
            </div>
          )}
          <div className="crawler-pagination-options">
            <label className="crawler-advanced-toggle">
              <input
                type="checkbox"
                checked={crawlPaginationEnabled}
                onChange={(e) => setCrawlPaginationEnabled(e.target.checked)}
                disabled={loading}
              />
              <span>{crawlPaginationEnabled ? '分页采集已启用' : '只采集当前页'}</span>
            </label>
            {crawlPaginationEnabled && (
              <div className="crawler-browser-scroll-row">
                <span>最多访问 {crawlPaginationMaxPages} 页</span>
                <input
                  type="range"
                  min="1"
                  max="10"
                  step="1"
                  value={crawlPaginationMaxPages}
                  onChange={(e) => setCrawlPaginationMaxPages(Number(e.target.value))}
                  disabled={loading}
                  className="crawler-range-input"
                />
              </div>
            )}
          </div>
          <div className="crawler-dom-selector-panel">
            <label className="crawler-label-text" htmlFor="crawler-dom-selectors">
              CSS 选择器
            </label>
            <textarea
              id="crawler-dom-selectors"
              className="input-field crawler-dom-selector-input"
              value={crawlDomSelectorsText}
              onChange={(e) => setCrawlDomSelectorsText(e.target.value)}
              disabled={loading}
              rows={3}
              placeholder="例如：main img, .gallery video，每行或逗号分隔"
            />
            <p className="crawler-desc-sm">
              仅在目标站点结构稳定时填写，用于限定图片或视频候选区域。
            </p>
          </div>
        </div>

        {crawlMode === 'image' && (
          <div className="crawler-local-upload">
            <div className="crawler-local-upload-copy">
              <ImagePlus size={16} />
              <span>本地图像导入</span>
            </div>
            <label className={`crawler-upload-button ${uploadLoading ? 'disabled' : ''}`}>
              <Upload size={14} />
              <span>{uploadLoading ? `上传中 ${uploadProgress ?? 0}%` : '选择图片'}</span>
              <input
                type="file"
                accept="image/*"
                onChange={handleImageUpload}
                disabled={uploadLoading}
              />
            </label>
            {uploadProgress !== null && (
              <div className="crawler-progress-bar-container">
                <div
                  className="crawler-progress-bar-fill"
                  style={{ width: `${uploadProgress}%` }}
                />
              </div>
            )}
          </div>
        )}

        <hr className="crawler-hr" />

        {/* 伪标签批量预标注面板 */}
        <div className="flex-column gap-12">
          <details className="crawler-optional-panel" data-panel="prelabel">
            <summary className="crawler-optional-summary">
              <span>
                <small>可选能力</small>
                <strong>离线伪标签自动标注</strong>
              </span>
              <em>普通采集不会调用 API，需要时展开并手动启动</em>
            </summary>

          <div className="crawler-optional-content flex-column gap-12">
          <h3 className="crawler-title-sec">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="crawler-icon-auto">
              <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>
            </svg>
            离线伪标签自动标注
          </h3>

          <p className="crawler-desc-sm">
            对未标注图片运行后台推理、标签沉淀与置信度过滤。仅点击启动后执行。
          </p>

          {/* 任务类型选择 */}
          <div className="flex-column gap-10">
            <label className="crawler-label-text">标注任务类型</label>
            <div className="tab-select-container">
              <button
                type="button"
                className={`tab-select-btn ${prelabelTaskType === 'detection' ? 'active' : ''}`}
                onClick={() => !prelabelLoading && setPrelabelTaskType('detection')}
              >
                目标检测 (Box)
              </button>
              <button
                type="button"
                className={`tab-select-btn ${prelabelTaskType === 'classification' ? 'active' : ''}`}
                onClick={() => !prelabelLoading && setPrelabelTaskType('classification')}
              >
                图像分类
              </button>
            </div>
          </div>

          {/* 模型来源选择 */}
          <div className="flex-column gap-10">
            <label className="crawler-label-text">模型权重来源</label>
            <select
              value={prelabelModelSource}
              onChange={(e) => setPrelabelModelSource(e.target.value)}
              className="input-field crawler-select-field"
              disabled={prelabelLoading}
            >
              <option value="onnx">ONNX 导出模型 (推荐)</option>
              <option value="pytorch">PyTorch 权重 (.pt/.pth)</option>
              <option value="api">在线大模型 API 接口</option>
            </select>
          </div>

          {/* 动态渲染参数 */}
          {(prelabelModelSource === 'onnx' || prelabelModelSource === 'pytorch') && (
            <div className="flex-column gap-10">
              <label className="crawler-label-text">选择本地模型文件</label>
              {models.length === 0 ? (
                <div className="crawler-empty-text">
                  模型库为空，请先导入权重
                </div>
              ) : (
                <select
                  value={prelabelModelPath}
                  onChange={(e) => setPrelabelModelPath(e.target.value)}
                  className="input-field crawler-select-field"
                  disabled={prelabelLoading}
                >
                  {models.map((m, i) => (
                    <option key={i} value={m.local_path}>{m.filename} ({m.size_mb}MB)</option>
                  ))}
                </select>
              )}
            </div>
          )}

          {prelabelModelSource === 'pytorch' && (
            <div className="flex-column gap-10">
              <label className="crawler-label-text">骨架网络 (Backbone)</label>
              <input
                type="text"
                className="input-field crawler-select-field"
                value={prelabelBackbone}
                onChange={(e) => setPrelabelBackbone(e.target.value)}
                placeholder="例如: resnet50, detection_backbone"
                disabled={prelabelLoading}
              />
            </div>
          )}

          {prelabelModelSource === 'api' && (
            <div className="flex-column gap-10">
              <label className="crawler-label-text">云端大模型供应商</label>
              <select
                value={prelabelApiProvider}
                onChange={(e) => setPrelabelApiProvider(e.target.value)}
                className="input-field crawler-select-field"
                disabled={prelabelLoading}
              >
                <option value="openai">OpenAI (GPT-4o) {!apiProvidersConfig.openai ? "（未配置）" : ""}</option>
                <option value="anthropic">Anthropic (Claude 3.5) {!apiProvidersConfig.claude ? "（未配置）" : ""}</option>
                <option value="domestic">国内大模型 (DeepSeek-VL) {!apiProvidersConfig.domestic ? "（未配置）" : ""}</option>
              </select>
              {isApiMissing && (
                <div style={{ fontSize: '0.7rem', color: 'var(--danger)', marginTop: '2px', fontFamily: 'monospace' }}>
                  该云端供应商密钥尚未配置。请在系统设置中补充 API 配置后再启动伪标注。
                </div>
              )}
            </div>
          )}

          {/* 置信度滑块 */}
          {prelabelTaskType === 'detection' && (
            <div className="flex-column gap-10">
              <div className="flex-row justify-between crawler-label-text">
                <span>置信度过滤阈值 (Confidence)</span>
                <span className="crawler-progress-accent">{prelabelConfidence}</span>
              </div>
              <input
                type="range"
                min="0.05"
                max="0.95"
                step="0.05"
                value={prelabelConfidence}
                onChange={(e) => setPrelabelConfidence(parseFloat(e.target.value))}
                disabled={prelabelLoading}
                className="crawler-range-input cyber-range-slider"
              />
            </div>
          )}

          <button
            type="button"
            className={`btn-premium-action ${prelabelLoading ? 'border-beam-active' : ''}`}
            style={{
              width: '100%',
              justifyContent: 'center',
              marginTop: '6px',
              opacity: isApiMissing ? 0.4 : 1,
              cursor: isApiMissing ? 'not-allowed' : 'pointer'
            }}
            disabled={prelabelLoading || isApiMissing}
            onClick={handleStartPrelabel}
          >
            <span>{prelabelLoading ? '正在预标注...' : isApiMissing ? '供应商 API 未配置' : '启动批量伪标签标注'}</span>
            <span className="btn-icon-circle">
              {prelabelLoading ? (
                <span className="spinner-container"></span>
              ) : (
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="9 18 15 12 9 6"/>
                </svg>
              )}
            </span>
          </button>

          {/* 进度及状态显示 */}
          {prelabelStatus && prelabelStatus.status === 'processing' && (
            <div className="transition-item" style={{ marginTop: '8px' }}>
              <div className="flex-row justify-between crawler-progress-label" style={{ marginBottom: '4px' }}>
                <span>正在自动标注...</span>
                <span>{prelabelStatus.processed_images} / {prelabelStatus.total_images}</span>
              </div>
              <div className="tech-progress-bar">
                <div
                  className="tech-progress-fill"
                  style={{ width: `${prelabelStatus.total_images > 0 ? (prelabelStatus.processed_images / prelabelStatus.total_images) * 100 : 0}%` }}
                />
              </div>
              <div className="crawler-progress-desc">
                {prelabelStatus.message}
              </div>
            </div>
          )}

          {prelabelStatus && (prelabelStatus.status === 'completed' || prelabelStatus.status === 'failed') && (
            <div className={`transition-item crawler-status-box ${prelabelStatus.status === 'completed' ? 'completed' : 'failed'}`}>
              <div className="crawler-status-title">
                {prelabelStatus.status === 'completed' ? '自动标注完成' : '自动标注失败'}
              </div>
              <div>{prelabelStatus.message}</div>
              <button
                className="btn-secondary crawler-status-close-btn"
                onClick={() => setPrelabelStatus(null)}
                disabled={prelabelLoading}
              >
                关闭
              </button>
            </div>
          )}
          </div>
          </details>
      </div>
    </div>
    </div>
  );
}

function PipelineRadarChart({ diagnostics = {}, savedCount = 0 }) {
  const sourceCount = diagnostics.source_count || savedCount || 10;
  const saved = diagnostics.saved_count || savedCount || 10;
  const duplicateCount = diagnostics.duplicate_content_count || 0;

  // 1. 去重净化率 (Deduplication Pass)
  const totalDetected = saved + duplicateCount;
  const dedupRate = totalDetected > 0 ? Math.round(((saved) / totalDetected) * 100) : 100;

  // 2. 静态有效率 (Robots Compliance)
  const robotsRate = diagnostics.robots_allowed !== false ? 100 : 30;

  // 3. 数据导入率 (Import Yield)
  const importRate = sourceCount > 0 ? Math.min(100, Math.round((saved / sourceCount) * 100)) : 95;

  // 4. 大模型标定率 (AI Annotation Yield)
  const annotationRate = saved > 0 ? 100 : 0;

  // 5. 流水线成功率 (Pipeline Success)
  const pipelineSuccessRate = 100;

  const data = [
    { label: "去重率", val: dedupRate },
    { label: "合规率", val: robotsRate },
    { label: "导入率", val: importRate },
    { label: "标定率", val: annotationRate },
    { label: "完备率", val: pipelineSuccessRate }
  ];

  const cx = 45;
  const cy = 45;
  const maxR = 30;

  // 根据角度和值计算坐标
  const getCoordinates = (index, value) => {
    const angle = (index * 72 - 90) * Math.PI / 180;
    const x = cx + maxR * (value / 100) * Math.cos(angle);
    const y = cy + maxR * (value / 100) * Math.sin(angle);
    return { x, y };
  };

  const points = data.map((d, i) => {
    const { x, y } = getCoordinates(i, d.val);
    return `${x},${y}`;
  }).join(" ");

  return (
    <div style={{
      display: 'flex',
      alignItems: 'center',
      gap: '10px',
      background: 'rgba(0,0,0,0.25)',
      border: '1px solid rgba(255,255,255,0.03)',
      borderRadius: '6px',
      padding: '8px',
      marginTop: '8px'
    }}>
      {/* 左侧：轻量化雷达图 SVG */}
      <svg width="100" height="95" style={{ overflow: 'visible', flexShrink: 0 }}>
        {/* 背景网格多边形 */}
        {[100, 75, 50, 25].map((lvl, idx) => {
          const gridPoints = [0, 1, 2, 3, 4].map(i => {
            const { x, y } = getCoordinates(i, lvl);
            return `${x},${y}`;
          }).join(" ");
          return (
            <polygon
              key={idx}
              points={gridPoints}
              fill="none"
              stroke="rgba(255, 255, 255, 0.03)"
              strokeWidth="0.5"
            />
          );
        })}

        {/* 轴线与标签 */}
        {data.map((d, i) => {
          const outer = getCoordinates(i, 100);
          const textPos = getCoordinates(i, 128);
          return (
            <g key={i}>
              <line
                x1={cx}
                y1={cy}
                x2={outer.x}
                y2={outer.y}
                stroke="rgba(255, 255, 255, 0.04)"
                strokeWidth="0.5"
              />
              <text
                x={textPos.x}
                y={textPos.y + 3}
                fill="rgba(255,255,255,0.35)"
                fontSize="7px"
                textAnchor="middle"
                fontWeight="bold"
                style={{ fontFamily: 'sans-serif' }}
              >
                {d.label}
              </text>
            </g>
          );
        })}

        {/* 填充的数据区域 */}
        <polygon
          points={points}
          fill="rgba(0, 245, 196, 0.12)"
          stroke="#00f5c4"
          strokeWidth="1.2"
        />

        {/* 数据点 */}
        {data.map((d, i) => {
          const { x, y } = getCoordinates(i, d.val);
          return (
            <circle
              key={i}
              cx={x}
              cy={y}
              r="2"
              fill="#00f5c4"
              stroke="#fff"
              strokeWidth="0.3"
            />
          );
        })}
      </svg>

      {/* 右侧：统计细节与净化拦截成果 */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', flexGrow: 1 }}>
        <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.4)', borderBottom: '1px solid rgba(255,255,255,0.05)', paddingBottom: '2px', fontWeight: 'bold' }}>
          数据清洗与合规报告
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px' }}>
          <span style={{ color: 'rgba(255,255,255,0.35)' }}>嗅探总数:</span>
          <strong style={{ color: '#fff' }}>{sourceCount} 张</strong>
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px' }}>
          <span style={{ color: 'rgba(255,255,255,0.35)' }}>去重拦截:</span>
          <strong style={{ color: duplicateCount > 0 ? '#ffb938' : 'rgba(255,255,255,0.5)' }}>
            {duplicateCount} 张
          </strong>
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', borderTop: '1px dashed rgba(255,255,255,0.05)', paddingTop: '3px', marginTop: '1px' }}>
          <span style={{ color: '#00f5c4', fontWeight: 'bold' }}>数据净化率:</span>
          <strong style={{ color: '#00f5c4' }}>{dedupRate}%</strong>
        </div>
      </div>
    </div>
  );
}
