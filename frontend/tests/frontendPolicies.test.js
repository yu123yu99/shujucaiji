import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const readSource = (relativePath) =>
  readFile(new URL(`../${relativePath}`, import.meta.url), 'utf8');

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
  assert.match(diagnosticsPanel, /source_count/);
  assert.match(diagnosticsPanel, /source_url_preview/);
  assert.match(diagnosticsPanel, /duplicate_content_count/);
  assert.match(diagnosticsPanel, /内容重复/);
  assert.match(diagnosticsPanel, /pages_visited/);
  assert.match(diagnosticsPanel, /访问页面/);
  assert.match(diagnosticsPanel, /diagnostics\.manifest_path/);
  assert.match(crawlerStyles, /\.crawler-diagnostics-panel/);
  assert.match(crawlerStyles, /\.crawler-diagnostics-grid/);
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
  assert.match(apiService, /JSON\.stringify\(\{ url, \.\.\.crawlOptions \}\)/);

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
  assert.match(crawlerTab, /apiService\.crawlImages\(url, crawlOptions\)/);
  assert.match(crawlerTab, /apiService\.crawlVideos\(url, crawlOptions\)/);

  assert.match(crawlerForm, /crawler-advanced-crawl-card/);
  assert.match(crawlerForm, /crawlBrowserFallbackEnabled/);
  assert.match(crawlerForm, /setCrawlBrowserFallbackEnabled/);
  assert.match(crawlerForm, /crawlBrowserScrollSteps/);
  assert.match(crawlerForm, /crawlPaginationEnabled/);
  assert.match(crawlerForm, /crawlPaginationMaxPages/);
  assert.match(crawlerForm, /crawler-pagination-options/);
  assert.match(crawlerStyles, /\.crawler-advanced-crawl-card/);
  assert.match(crawlerStyles, /\.crawler-pagination-options/);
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
  const [activeLearning, celeryRuns] = await Promise.all([
    readSource('src/components/ActiveLearningDashboard.jsx'),
    readSource('src/components/CeleryRunsMonitorHUD.jsx')
  ]);

  assert.doesNotMatch(activeLearning, /Math\.random/);
  assert.doesNotMatch(celeryRuns, /Math\.random|mockMetrics/);
});

test('health panel uses the authenticated API client instead of EventSource', async () => {
  const source = await readSource('src/components/SystemHealthPanel.jsx');
  assert.doesNotMatch(source, /new EventSource/);
  assert.match(source, /apiService\.getCeleryWorkers/);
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
  assert.match(modelTab, /createAuthenticatedWebSocket\('\/finetune\/status\/ws'\)/);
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

test('labeling and fine-tuning task copy is centralized for general platform use', async () => {
  const [taskConfig, labelerSidebar, labelerCanvas, labelerTab, modelTab] = await Promise.all([
    readSource('src/config/annotationTasks.js'),
    readSource('src/components/LabelerSidebar.jsx'),
    readSource('src/components/LabelerCanvas.jsx'),
    readSource('src/components/LabelerTab.jsx'),
    readSource('src/components/ModelTab.jsx')
  ]);

  assert.match(taskConfig, /ANNOTATION_TASKS/);
  assert.match(taskConfig, /supportsFineTune/);
  assert.match(taskConfig, /sample_type/);
  assert.match(taskConfig, /object, defect/);
  assert.match(labelerSidebar, /ANNOTATION_TASKS\.map/);
  assert.match(labelerCanvas, /getAnnotationTaskConfig/);
  assert.match(labelerTab, /ANNOTATION_PROMPT_COPY/);
  assert.match(modelTab, /FINE_TUNE_TASKS\.map/);
  assert.match(modelTab, /selectedTaskConfig\.fineTuneDescription/);
  assert.doesNotMatch(labelerSidebar, /placeholder="例如: cat"/);
  assert.doesNotMatch(labelerTab, /例如: dog, face/);
  assert.doesNotMatch(modelTab, /name:\s*'cat'|name:\s*'dog'|如: cat|猫 \(Cat\)|狗 \(Dog\)/);
});

test('fine-tuning model defaults are centralized outside the model page', async () => {
  const [presetConfig, modelTab, apiService] = await Promise.all([
    readSource('src/config/modelTrainingPresets.js'),
    readSource('src/components/ModelTab.jsx'),
    readSource('src/services/api.js')
  ]);

  assert.match(presetConfig, /FINE_TUNE_MODEL_PRESETS/);
  assert.match(presetConfig, /mergeFineTuneModelPresets/);
  assert.match(presetConfig, /defaultModelPath/);
  assert.match(presetConfig, /backboneOptions/);
  assert.match(apiService, /getModelRoles/);
  assert.match(apiService, /\/config\/model-roles/);
  assert.match(modelTab, /modelRoleStatus/);
  assert.match(modelTab, /model-role-status/);
  assert.match(modelTab, /模型角色配置不可用/);
  assert.match(modelTab, /apiService\.getModelRoles/);
  assert.match(modelTab, /mergeFineTuneModelPresets/);
  assert.match(modelTab, /fineTunePresets\[taskType\]/);
  assert.match(modelTab, /selectedFineTunePreset\.backboneOptions\.map/);
  assert.match(modelTab, /const modelBadgeLabel = isONNX \? 'ONNX' : isDetectionFamily \? '检测' : 'PyTorch'/);
  assert.doesNotMatch(presetConfig, /defaultModelPath:\s*'data\/models\//);
  assert.doesNotMatch(modelTab, /data\/models\/yolov8n\.pt/);
  assert.doesNotMatch(modelTab, /data\/models\/yolov8n-seg\.pt/);
  assert.doesNotMatch(modelTab, /YOLOv8 Nano \(yolov8n\)/);
  assert.doesNotMatch(modelTab, /YOLOv8n-seg/);
  assert.doesNotMatch(modelTab, /endsWith\('\.pt'\)\s*\|\|\s*m\.filename\.includes\('yolo'\)/);
});

test('fine-tuning checks dataset readiness before dispatching a training task', async () => {
  const [modelTab, apiService, styles] = await Promise.all([
    readSource('src/components/ModelTab.jsx'),
    readSource('src/services/api.js'),
    readSource('src/components/ModelTab.css')
  ]);

  assert.match(apiService, /getFineTuneReadiness/);
  assert.match(apiService, /\/finetune\/readiness/);
  assert.match(modelTab, /apiService\.getFineTuneReadiness/);
  assert.match(modelTab, /model-readiness-panel/);
  assert.match(modelTab, /readinessReport\?\.ready === false/);
  assert.match(modelTab, /训练数据尚未就绪/);
  assert.match(styles, /\.model-readiness-panel/);
  assert.match(styles, /\.model-readiness-metrics/);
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

test('quantization HUD requires real model input and backend reports', async () => {
  const [roleConfig, quantizationHud] = await Promise.all([
    readSource('src/config/modelRolePresets.js'),
    readSource('src/components/QuantizationDiagnosticsHUD.jsx')
  ]);

  assert.match(roleConfig, /DEFAULT_QUANTIZATION_MODEL_ROLE/);
  assert.match(roleConfig, /modelPath:\s*''/);
  assert.match(quantizationHud, /DEFAULT_QUANTIZATION_MODEL_ROLE/);
  assert.match(quantizationHud, /res\.status === 'success' && res\.report/);
  assert.match(quantizationHud, /setQuantError/);
  assert.doesNotMatch(quantizationHud, /data\/models\/resnet50\.onnx/);
  assert.doesNotMatch(quantizationHud, /fp32_size_mb:\s*\d/);
  assert.doesNotMatch(quantizationHud, /compression_ratio:\s*\d/);
  assert.doesNotMatch(quantizationHud, /map_fp32:\s*0\./);
});

test('user-facing detection workflow copy stays framework-neutral', async () => {
  const [
    taskConfig,
    trainingPresets,
    assetSidebar,
    processorCanvas,
    videoTaskPanel,
    crawlerForm
  ] = await Promise.all([
    readSource('src/config/annotationTasks.js'),
    readSource('src/config/modelTrainingPresets.js'),
    readSource('src/components/AssetSidebar.jsx'),
    readSource('src/components/ProcessorCanvas.jsx'),
    readSource('src/components/VideoTaskPanel.jsx'),
    readSource('src/components/CrawlerForm.jsx')
  ]);

  assert.match(taskConfig, /标准检测训练集/);
  assert.match(taskConfig, /实例分割训练集/);
  assert.match(trainingPresets, /轻量检测骨架/);
  assert.match(trainingPresets, /标准分割骨架/);
  assert.match(assetSidebar, /检测数据集（YOLO 格式）/);
  assert.match(videoTaskPanel, /实时融合检测模型/);
  assert.match(processorCanvas, /兼容检测输出格式/);
  assert.match(crawlerForm, /detection_backbone/);
  assert.doesNotMatch(taskConfig, /标准 YOLO 训练集|YOLOv8-seg 结构/);
  assert.doesNotMatch(trainingPresets, /YOLOv8 Nano|YOLOv8 Segmentation/);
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
