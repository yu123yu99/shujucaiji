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
