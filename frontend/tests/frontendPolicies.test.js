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
