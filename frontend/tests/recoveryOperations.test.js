import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';


const readSource = relativePath => readFile(
  new URL(`../${relativePath}`, import.meta.url),
  'utf8'
);


test('API client exposes database recovery and processing retry operations', async () => {
  const source = await readSource('src/services/api.js');

  assert.match(source, /async getDatabaseBackups\(\)/);
  assert.match(source, /async createDatabaseBackup\(\)/);
  assert.match(source, /async verifyDatabaseBackup\(filename\)/);
  assert.match(source, /async getDatabaseRestorePreflight\(filename\)/);
  assert.match(source, /async retryAssetProcessingJob\(jobId\)/);
  assert.match(source, /async recoverExpiredAssetProcessingJobs\(\)/);
  assert.match(source, /\/assets\/processing-jobs\/recover-expired/);
  assert.match(source, /async createAssetProcessingJobsBatch\(payload\)/);
  assert.match(source, /\/assets\/processing-jobs\/batch/);
});


test('system health panel delegates database recovery UI to a focused component', async () => {
  const [healthPanel, recoveryPanel, styles] = await Promise.all([
    readSource('src/components/SystemHealthPanel.jsx'),
    readSource('src/components/system/DatabaseRecoveryPanel.jsx'),
    readSource('src/components/system/DatabaseRecoveryPanel.css')
  ]);

  assert.match(healthPanel, /import DatabaseRecoveryPanel from '\.\/system\/DatabaseRecoveryPanel';/);
  assert.match(healthPanel, /<DatabaseRecoveryPanel showToast=\{showToast\} \/>/);
  assert.match(healthPanel, /pg_dump_exists/);
  assert.match(healthPanel, /pg_restore_exists/);
  assert.match(recoveryPanel, /apiService\.getDatabaseBackups/);
  assert.match(recoveryPanel, /apiService\.createDatabaseBackup/);
  assert.match(recoveryPanel, /apiService\.verifyDatabaseBackup/);
  assert.match(recoveryPanel, /apiService\.getDatabaseRestorePreflight/);
  assert.match(recoveryPanel, /requires_platform_shutdown/);
  assert.match(styles, /\.database-recovery-panel/);
});


test('processing queue only offers manual retry for failed jobs', async () => {
  const [source, eventTimeline] = await Promise.all([
    readSource('src/components/GenericAssetJobQueue.jsx'),
    readSource('src/components/ProcessingJobEventTimeline.jsx')
  ]);

  assert.match(source, /apiService\.retryAssetProcessingJob\(jobId\)/);
  assert.match(source, /job\.status === 'failed'/);
  assert.match(source, /重新排队/);
  assert.match(source, /retryingJobId/);
  assert.match(eventTimeline, /manual_retry_queued: '已重新排队'/);
});


test('processing queue exposes an explicit expired lease recovery action', async () => {
  const source = await readSource('src/components/GenericAssetJobQueue.jsx');

  assert.match(source, /apiService\.recoverExpiredAssetProcessingJobs\(\)/);
  assert.match(source, /handleRecoverExpired/);
  assert.match(source, /recoveringExpired/);
  assert.match(source, /恢复过期任务/);
  assert.match(source, /recovered_count/);
});


test('processing queue can submit selected assets as a batch job', async () => {
  const [workbench, queue, apiService] = await Promise.all([
    readSource('src/components/GenericAssetWorkbench.jsx'),
    readSource('src/components/GenericAssetJobQueue.jsx'),
    readSource('src/services/api.js')
  ]);

  assert.match(apiService, /async createAssetProcessingJobsBatch\(payload\)/);
  assert.match(workbench, /selectedBatchAssetIds=\{selectedBatchAssetIds\}/);
  assert.match(queue, /selectedBatchAssetIds = \[\]/);
  assert.match(queue, /handleBatchSubmit/);
  assert.match(queue, /apiService\.createAssetProcessingJobsBatch/);
  assert.match(queue, /批量提交任务/);
  assert.match(queue, /created_count/);
  assert.match(queue, /skipped_count/);
  assert.match(queue, /error_count/);
});
