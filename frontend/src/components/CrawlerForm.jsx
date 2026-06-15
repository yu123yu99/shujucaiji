import { ImagePlus, Upload } from 'lucide-react';

/**
 * 采集控制与离线自动预标注配置表单组件
 * 符合 SOLID 单一职责原则，将网址抓取表单与复杂的伪标签自动批量处理面板合并封装
 */
export default function CrawlerForm({
  crawlMode,
  setCrawlMode,
  url,
  setUrl,
  loading,
  handleCrawl,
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
  setCrawlBrowserScrollSteps = () => {}
}) {
  const currentProviderKey = prelabelApiProvider === 'anthropic' ? 'claude' : prelabelApiProvider;
  const isApiMissing = prelabelModelSource === 'api' && !apiProvidersConfig[currentProviderKey];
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

        <p className="crawler-desc">
          {crawlMode === 'image'
            ? '输入包含图片的网页 URL，系统将自动嗅探并下载其中的主流格式图片并录入。'
            : '输入网页 URL，提取其中的多媒体视频资源，自动切片并建立离线数据集。'}
        </p>

        <form onSubmit={handleCrawl} className="flex-column gap-12">
          <input
            type="url"
            placeholder={crawlMode === 'image' ? "https://example.com/gallery" : "https://example.com/video-page"}
            className="input-field"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            disabled={loading}
            required
          />
          <button type="submit" className="btn-premium-action" style={{ width: '100%', justifyContent: 'center' }} disabled={loading}>
            <span>{loading ? '正在采集...' : '开始采集'}</span>
            <span className="btn-icon-circle">
              {loading ? (
                <span className="spinner-container"></span>
              ) : (
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="9 18 15 12 9 6"/>
                </svg>
              )}
            </span>
          </button>
        </form>

        <div className="crawler-advanced-crawl-card">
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
            <div className="crawler-browser-options">
              <label className="crawler-label-text">页面滚动步数</label>
              <div className="crawler-browser-scroll-row">
                <input
                  type="range"
                  min="1"
                  max="8"
                  step="1"
                  value={crawlBrowserScrollSteps}
                  onChange={(e) => setCrawlBrowserScrollSteps(Number(e.target.value))}
                  disabled={loading}
                  className="crawler-range-input"
                />
                <span>{crawlBrowserScrollSteps}</span>
              </div>
            </div>
          )}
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
          <h3 className="crawler-title-sec">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="crawler-icon-auto">
              <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>
            </svg>
            离线伪标签自动标注
          </h3>

          <p className="crawler-desc-sm">
            一键对海量未标注图片运行后台推理、标签沉淀与置信度过滤。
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
                <option value="openai">OpenAI (GPT-4o) {!apiProvidersConfig.openai ? " ⚠️ 未配置" : ""}</option>
                <option value="anthropic">Anthropic (Claude 3.5) {!apiProvidersConfig.claude ? " ⚠️ 未配置" : ""}</option>
                <option value="domestic">国内大模型 (DeepSeek-VL) {!apiProvidersConfig.domestic ? " ⚠️ 未配置" : ""}</option>
              </select>
              {isApiMissing && (
                <div style={{ fontSize: '0.7rem', color: 'var(--danger)', marginTop: '2px', fontFamily: 'monospace' }}>
                  ⚠️ 警告: 该云端供应商密钥尚未配置！请点击顶部齿轮/钥匙图标，在“云端 API settings”中更新后才能启动伪标注。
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
            <span>{prelabelLoading ? '正在预标注...' : isApiMissing ? '⚠️ 供应商 API 未配置' : '🚀 启动批量伪标签标注'}</span>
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
                {prelabelStatus.status === 'completed' ? '🎉 自动标注完成' : '❌ 自动标注失败'}
              </div>
              <div>{prelabelStatus.message}</div>
              <button
                className="btn-secondary crawler-status-close-btn"
                onClick={() => setPrelabelStatus(null)}
              >
                关闭
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
