import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';

const STATUS_LABELS = {
  queued: '排队中',
  running: '运行中',
  success: '已完成',
  empty: '未发现资源',
  blocked: '已拦截',
  canceled: '已取消',
  error: '失败'
};

const MEDIA_TYPE_LABELS = {
  image: '图片',
  video: '视频'
};

const JOB_STATUS_FILTERS = [
  { value: '', label: '全部任务' },
  { value: 'queued', label: '排队中' },
  { value: 'running', label: '运行中' },
  { value: 'success', label: '已完成' },
  { value: 'error', label: '失败' },
  { value: 'blocked', label: '已拦截' },
  { value: 'canceled', label: '已取消' },
  { value: 'empty', label: '无资源' }
];

const RETRYABLE_JOB_STATUSES = new Set(['error', 'blocked', 'canceled', 'empty']);

function formatJobTime(value) {
  if (!value) return '刚刚';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString();
}

function statusClass(status) {
  if (status === 'success') return 'is-success';
  if (status === 'blocked') return 'is-blocked';
  if (status === 'error') return 'is-error';
  if (status === 'running') return 'is-running';
  if (status === 'queued') return 'is-queued';
  if (status === 'canceled') return 'is-canceled';
  return 'is-neutral';
}

function summarizeDiagnostics(diagnostics) {
  if (!diagnostics || typeof diagnostics !== 'object') return '';
  return diagnostics.message
    || diagnostics.error
    || diagnostics.stage
    || diagnostics.status
    || '';
}

function renderJson(value) {
  if (!value || (typeof value === 'object' && Object.keys(value).length === 0)) {
    return '暂无记录';
  }
  return JSON.stringify(value, null, 2);
}

export default function CrawlerJobList({
  jobs = [],
  loading = false,
  queueWorkerStatus = null,
  queueWorkerLoading = false,
  statusFilter = '',
  selectedJob = null,
  detailLoading = false,
  onStatusFilterChange = () => {},
  onOpenJobDetail = () => {},
  onCloseJobDetail = () => {},
  onRefresh = () => {},
  onRestoreJob = () => {},
  onRetryJob = () => {},
  onRetryJobs = () => {},
  onExecuteJob = () => {},
  onCancelJob = () => {},
  onExecuteNext = () => {},
  onExecuteQueue = () => {},
  onStartWorker = () => {},
  onStopWorker = () => {}
}) {
  const [selectedRetryJobIds, setSelectedRetryJobIds] = useState(() => new Set());
  const hasQueuedJobs = jobs.some((job) => job.status === 'queued');
  const workerRunning = !!queueWorkerStatus?.running;
  const workerExecuted = queueWorkerStatus?.total_executed || 0;
  const workerFailed = queueWorkerStatus?.total_failed || 0;
  const failedJobs = jobs.filter((job) => ['error', 'blocked'].includes(job.status));
  const jobStats = jobs.reduce(
    (stats, job) => {
      const status = job.status || 'unknown';
      stats.total += 1;
      stats[status] = (stats[status] || 0) + 1;
      return stats;
    },
    { total: 0, queued: 0, running: 0, success: 0, error: 0, blocked: 0, canceled: 0, empty: 0 }
  );

  useEffect(() => {
    if (!selectedJob) return undefined;
    const previousOverflow = document.body.style.overflow;
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') onCloseJobDetail();
    };
    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [onCloseJobDetail, selectedJob]);

  useEffect(() => {
    const selectableIds = new Set(
      jobs
        .filter((job) => RETRYABLE_JOB_STATUSES.has(job.status))
        .map((job) => job.job_id)
    );
    setSelectedRetryJobIds((current) => {
      const next = new Set([...current].filter((jobId) => selectableIds.has(jobId)));
      if (next.size === current.size && [...next].every((jobId) => current.has(jobId))) {
        return current;
      }
      return next;
    });
  }, [jobs]);

  const toggleRetrySelection = (jobId) => {
    setSelectedRetryJobIds((current) => {
      const next = new Set(current);
      if (next.has(jobId)) next.delete(jobId);
      else next.add(jobId);
      return next;
    });
  };

  const handleBulkRetry = async () => {
    const jobIds = [...selectedRetryJobIds];
    if (jobIds.length === 0) return;
    const succeeded = await onRetryJobs(jobIds);
    if (succeeded !== false) setSelectedRetryJobIds(new Set());
  };

  const detailModal = selectedJob && createPortal(
    <div
      className="crawler-job-detail-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onCloseJobDetail();
      }}
    >
      <section
        className="crawler-job-detail-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="crawler-job-detail-title"
      >
        <header className="crawler-job-detail-header">
          <div>
            <span className="crawler-advanced-kicker">任务复盘</span>
            <h3 id="crawler-job-detail-title">采集任务详情</h3>
            <code>{selectedJob.job_id}</code>
          </div>
          <button type="button" onClick={onCloseJobDetail} aria-label="关闭任务详情">
            关闭
          </button>
        </header>

        <div className="crawler-job-detail-summary">
          <div>
            <span>状态</span>
            <strong>{STATUS_LABELS[selectedJob.status] || selectedJob.status}</strong>
          </div>
          <div>
            <span>阶段</span>
            <strong>{selectedJob.stage || '-'}</strong>
          </div>
          <div>
            <span>保存/入库</span>
            <strong>{selectedJob.saved_count ?? 0}/{selectedJob.imported_count ?? 0}</strong>
          </div>
          <div>
            <span>尝试次数</span>
            <strong>{selectedJob.attempt_count ?? 0}/{selectedJob.max_attempts ?? 1}</strong>
          </div>
        </div>

        <div className="crawler-job-detail-source">
          <span>来源地址</span>
          <code>{selectedJob.target_url}</code>
          {selectedJob.message && <p>{selectedJob.message}</p>}
          {selectedJob.manifest_path && (
            <p>
              Manifest: <code>{selectedJob.manifest_path}</code>
            </p>
          )}
        </div>

        <div className="crawler-job-detail-grid">
          <article>
            <h4>请求参数</h4>
            <pre className="crawler-job-detail-json">{renderJson(selectedJob.request_options)}</pre>
          </article>
          <article>
            <h4>来源合规信息</h4>
            <pre className="crawler-job-detail-json">{renderJson(selectedJob.source_governance)}</pre>
          </article>
          <article>
            <h4>执行诊断</h4>
            <pre className="crawler-job-detail-json">{renderJson(selectedJob.diagnostics)}</pre>
          </article>
          <article>
            <h4>可恢复请求</h4>
            <pre className="crawler-job-detail-json">{renderJson(selectedJob.retry_request)}</pre>
          </article>
        </div>

        <footer className="crawler-job-detail-footer">
          {RETRYABLE_JOB_STATUSES.has(selectedJob.status) && (
            <button
              type="button"
              className="crawler-job-requeue"
              onClick={() => onRetryJob(selectedJob)}
              disabled={loading}
            >
              重新入队
            </button>
          )}
          <button
            type="button"
            className="crawler-job-detail-restore"
            onClick={() => onRestoreJob(selectedJob.job_id)}
            disabled={loading}
          >
            恢复参数到采集表单
          </button>
          <button type="button" onClick={onCloseJobDetail}>
            返回任务列表
          </button>
        </footer>
      </section>
    </div>,
    document.body
  );

  return (
    <>
      <section className="crawler-job-panel" aria-live="polite">
        <div className="crawler-job-header">
          <div>
            <span className="crawler-advanced-kicker">采集任务</span>
            <strong>最近任务记录</strong>
          </div>
          <div className="crawler-job-header-actions">
            <select
              className="crawler-job-filter-select"
              value={statusFilter}
              onChange={(event) => onStatusFilterChange(event.target.value)}
              disabled={loading}
              aria-label="筛选采集任务状态"
            >
              {JOB_STATUS_FILTERS.map((item) => (
                <option key={item.value || 'all'} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="crawler-job-refresh"
              onClick={onRefresh}
              disabled={loading}
            >
              刷新
            </button>
            <button
              type="button"
              className="crawler-job-bulk-retry"
              onClick={handleBulkRetry}
              disabled={loading || selectedRetryJobIds.size === 0}
            >
              重新入队选中项{selectedRetryJobIds.size > 0 ? ` (${selectedRetryJobIds.size})` : ''}
            </button>
            <button
              type="button"
              className="crawler-job-execute-next"
              onClick={onExecuteNext}
              disabled={loading || !hasQueuedJobs}
            >
              执行下一条
            </button>
            <button
              type="button"
              className="crawler-job-execute-queue"
              onClick={onExecuteQueue}
              disabled={loading || !hasQueuedJobs}
            >
              执行队列
            </button>
          </div>
        </div>

        <div className="crawler-job-summary-grid">
          <div>
            <span>当前视图</span>
            <strong>{jobStats.total}</strong>
          </div>
          <div>
            <span>排队</span>
            <strong>{jobStats.queued}</strong>
          </div>
          <div>
            <span>完成</span>
            <strong>{jobStats.success}</strong>
          </div>
          <div>
            <span>失败/拦截</span>
            <strong>{jobStats.error + jobStats.blocked}</strong>
          </div>
        </div>

        <div className={`crawler-job-worker-status ${workerRunning ? 'is-running' : 'is-idle'}`}>
          <div>
            <span>自动队列</span>
            <strong>{workerRunning ? '后台执行中' : '未启动'}</strong>
          </div>
          <small>
            已执行 {workerExecuted} 条
            {workerFailed > 0 ? ` · 失败 ${workerFailed} 条` : ''}
          </small>
          {queueWorkerStatus?.last_error && (
            <p className="crawler-job-worker-error">{queueWorkerStatus.last_error}</p>
          )}
          <div className="crawler-job-worker-actions">
            <button
              type="button"
              className="crawler-job-worker-start"
              onClick={onStartWorker}
              disabled={loading || queueWorkerLoading || workerRunning || !hasQueuedJobs}
            >
              启动自动队列
            </button>
            <button
              type="button"
              className="crawler-job-worker-stop"
              onClick={onStopWorker}
              disabled={queueWorkerLoading || !workerRunning}
            >
              停止队列
            </button>
          </div>
        </div>

        {failedJobs.length > 0 && (
          <div className="crawler-job-failure-panel">
            <strong>需要处理的失败任务</strong>
            {failedJobs.slice(0, 3).map((job) => (
              <div key={`failure-${job.job_id}`}>
                <span>{STATUS_LABELS[job.status] || job.status}</span>
                <p>{job.message || summarizeDiagnostics(job.diagnostics) || '没有记录失败原因'}</p>
              </div>
            ))}
          </div>
        )}

        {jobs.length === 0 ? (
          <p className="crawler-job-empty">
            还没有采集任务。完成一次图片或视频采集后，这里会记录状态、导入数量和来源清单。
          </p>
        ) : (
          <div className="crawler-job-list">
            {jobs.slice(0, 8).map((job) => (
              <article key={job.job_id} className={`crawler-job-card ${statusClass(job.status)}`}>
                <div className="crawler-job-card-top">
                  <div>
                    {RETRYABLE_JOB_STATUSES.has(job.status) && (
                      <label className="crawler-job-select">
                        <input
                          type="checkbox"
                          checked={selectedRetryJobIds.has(job.job_id)}
                          onChange={() => toggleRetrySelection(job.job_id)}
                          disabled={loading}
                          aria-label={`选择重试任务 ${job.job_id}`}
                        />
                        <span>选择</span>
                      </label>
                    )}
                    <span>{MEDIA_TYPE_LABELS[job.media_type] || job.media_type}</span>
                  </div>
                  <strong>{STATUS_LABELS[job.status] || job.status}</strong>
                </div>
                <code title={job.target_url}>{job.target_url}</code>
                <div className="crawler-job-meta">
                  <span>保存 {job.saved_count ?? 0}</span>
                  <span>入库 {job.imported_count ?? 0}</span>
                  <span>尝试 {job.attempt_count ?? 0}/{job.max_attempts ?? 1}</span>
                  {job.next_attempt_at && (
                    <span>下次重试 {formatJobTime(job.next_attempt_at)}</span>
                  )}
                  <span>{formatJobTime(job.updated_at || job.created_at)}</span>
                </div>
                {job.message && <p>{job.message}</p>}
                <div className="crawler-job-actions">
                  <button
                    type="button"
                    className="crawler-job-detail-button"
                    onClick={() => onOpenJobDetail(job)}
                    disabled={loading || detailLoading}
                  >
                    {detailLoading ? '加载详情...' : '查看详情'}
                  </button>
                  {job.status === 'queued' && (
                    <button
                      type="button"
                      className="crawler-job-execute"
                      onClick={() => onExecuteJob(job)}
                      disabled={loading}
                    >
                      执行任务
                    </button>
                  )}
                  {job.status === 'queued' && (
                    <button
                      type="button"
                      className="crawler-job-cancel"
                      onClick={() => onCancelJob(job)}
                      disabled={loading}
                    >
                      取消任务
                    </button>
                  )}
                  {RETRYABLE_JOB_STATUSES.has(job.status) && (
                    <button
                      type="button"
                      className="crawler-job-requeue"
                      onClick={() => onRetryJob(job)}
                      disabled={loading}
                    >
                      重新入队
                    </button>
                  )}
                  <button
                    type="button"
                    className="crawler-job-retry"
                    onClick={() => onRestoreJob(job.job_id)}
                    disabled={loading}
                  >
                    恢复参数
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
      {detailModal}
    </>
  );
}
