import { useCallback, useEffect, useMemo, useState } from 'react';
import { Cpu, ListChecks, Loader2, Play, RefreshCw, RotateCcw, Send } from 'lucide-react';

import { apiService } from '../services/api';
import { buildOperatorParameterDefaults } from '../utils/processingOperatorSchema';
import { buildProcessingMetricRows } from '../utils/processingMetrics';
import ProcessingJobEventTimeline from './ProcessingJobEventTimeline';
import ProcessingJobSummaryPanel from './ProcessingJobSummaryPanel';
import ProcessingWorkerStatusPanel from './ProcessingWorkerStatusPanel';


const DEFAULT_FORM = {
  operator: '',
  version: '',
  parameters: '{}',
  priority: '',
  maxAttempts: ''
};

const STOP_REASON_LABELS = {
  limit_reached: '达到数量上限',
  queue_empty: '队列已空',
  time_budget_exhausted: '达到时间预算'
};

const parseParameters = value => {
  let parsed;
  try {
    parsed = JSON.parse(value || '{}');
  } catch {
    throw new Error('处理参数必须是有效的 JSON。');
  }
  if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') {
    throw new Error('处理参数必须是 JSON 对象。');
  }
  return parsed;
};

const numberOrDefault = (value, fallback) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
};

const formatDurationSeconds = value => {
  const seconds = Number(value);
  return Number.isFinite(seconds) ? `${seconds}s` : '未配置';
};

const normalizeExecutionResult = (result, mode) => {
  const items = Array.isArray(result?.items)
    ? result.items
    : result?.job
      ? [result]
      : [];
  return {
    ...result,
    mode,
    items,
    processed_count: numberOrDefault(result?.processed_count, items.length),
    completed_count: numberOrDefault(
      result?.completed_count,
      result?.status === 'completed' ? items.length : 0
    ),
    failed_count: numberOrDefault(
      result?.failed_count,
      result?.status === 'failed' ? items.length : 0
    )
  };
};

const buildExecutionResultItems = executionResult =>
  Array.isArray(executionResult?.items) ? executionResult.items : [];

const buildOutputAssets = item => {
  const outputAssets = Array.isArray(item?.output_assets) ? item.output_assets : [];
  if (outputAssets.length > 0) return outputAssets;
  return item?.output_asset ? [item.output_asset] : [];
};

const describeOutputAssets = outputAssets => {
  if (outputAssets.length === 0) return '';
  if (outputAssets.length === 1) {
    const asset = outputAssets[0];
    return `派生资产 ${asset.asset_id || asset.name}`;
  }
  const firstAsset = outputAssets[0]?.asset_id || outputAssets[0]?.name;
  return `派生资产 ${outputAssets.length} 个${firstAsset ? ` · 首个 ${firstAsset}` : ''}`;
};


export default function GenericAssetJobQueue({
  selectedAssetId,
  selectedBatchAssetIds = [],
  selectedModality,
  workspaceId = '',
  capabilities = null,
  onChanged = () => {},
  showToast
}) {
  const defaultPriority = capabilities?.processing_jobs?.default_priority ?? 0;
  const defaultMaxAttempts = capabilities?.processing_jobs?.default_max_attempts;
  const localProcessingEnabled = Boolean(capabilities?.local_processing?.enabled);
  const localProcessingBatchLimit = capabilities?.local_processing?.default_batch_limit;
  const localProcessingTimeBudgetSeconds = capabilities?.local_processing?.max_batch_run_seconds;
  const localProcessingDefaultConcurrency = capabilities?.local_processing?.default_concurrency;
  const localProcessingMaxConcurrency = capabilities?.local_processing?.max_concurrency;
  const processingJobBatchCreateLimit = capabilities?.processing_jobs?.batch_create_limit;
  const [form, setForm] = useState({
    ...DEFAULT_FORM,
    priority: String(defaultPriority),
    maxAttempts: String(defaultMaxAttempts ?? '')
  });
  const [jobs, setJobs] = useState([]);
  const [operators, setOperators] = useState([]);
  const [allowUnregistered, setAllowUnregistered] = useState(true);
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [batchSubmitting, setBatchSubmitting] = useState(false);
  const [executing, setExecuting] = useState(false);
  const [executingQueued, setExecutingQueued] = useState(false);
  const [recoveringExpired, setRecoveringExpired] = useState(false);
  const [retryingJobId, setRetryingJobId] = useState('');
  const [executionResult, setExecutionResult] = useState(null);
  const [batchCreateResult, setBatchCreateResult] = useState(null);
  const [error, setError] = useState('');
  const [eventJobId, setEventJobId] = useState('');
  const [summaryRefreshKey, setSummaryRefreshKey] = useState(0);
  const selectedOperator = useMemo(
    () => operators.find(operator => operator.name === form.operator) || null,
    [form.operator, operators]
  );
  const executionResultItems = useMemo(
    () => buildExecutionResultItems(executionResult),
    [executionResult]
  );
  const batchAssetIds = useMemo(
    () => selectedBatchAssetIds.filter(assetId => String(assetId || '').trim()),
    [selectedBatchAssetIds]
  );

  const loadJobs = useCallback(async () => {
    if (!selectedAssetId) {
      setJobs([]);
      return;
    }
    setLoading(true);
    try {
      const response = await apiService.getAssetProcessingJobs({
        asset_id: selectedAssetId
      });
      setJobs(response.items || []);
      setError('');
    } catch (requestError) {
      setError(requestError.message || '处理任务读取失败。');
    } finally {
      setLoading(false);
    }
  }, [selectedAssetId]);

  const loadOperators = useCallback(async () => {
    if (!selectedModality) {
      setOperators([]);
      return;
    }
    try {
      const response = await apiService.getProcessingOperators({
        modality: selectedModality
      });
      setOperators(response.items || []);
      setAllowUnregistered(Boolean(response.allow_unregistered));
    } catch (requestError) {
      setOperators([]);
      setError(requestError.message || '处理算子注册表读取失败。');
    }
  }, [selectedModality]);

  useEffect(() => {
    loadJobs();
  }, [loadJobs]);

  useEffect(() => {
    loadOperators();
  }, [loadOperators]);

  useEffect(() => {
    setEventJobId(previous => {
      if (jobs.length === 0) {
        return '';
      }
      return jobs.some(job => job.job_id === previous)
        ? previous
        : jobs[0].job_id;
    });
  }, [jobs]);

  useEffect(() => {
    setForm(previous => ({
      ...previous,
      priority: previous.priority || String(defaultPriority),
      maxAttempts: previous.maxAttempts || String(defaultMaxAttempts ?? '')
    }));
  }, [defaultMaxAttempts, defaultPriority]);

  const updateField = event => {
    const { name, value } = event.target;
    setForm(previous => ({ ...previous, [name]: value }));
  };

  const updateOperator = event => {
    const operatorName = event.target.value;
    const operator = operators.find(item => item.name === operatorName);
    const defaults = operator
      ? buildOperatorParameterDefaults(operator.parameter_schema)
      : {};
    setForm(previous => ({
      ...previous,
      operator: operatorName,
      version: operator?.version || '',
      parameters: JSON.stringify(defaults, null, 2)
    }));
  };

  const buildJobPayload = () => {
    const parameters = parseParameters(form.parameters);
    const maxAttempts = Number.parseInt(form.maxAttempts, 10);
    return {
      operation: {
        name: form.operator.trim(),
        version: form.version.trim() || null,
        parameters,
        metrics: {}
      },
      priority: Number.parseInt(form.priority, 10),
      ...(Number.isInteger(maxAttempts) ? { max_attempts: maxAttempts } : {})
    };
  };

  const resetJobForm = () => {
    setForm({
      ...DEFAULT_FORM,
      priority: String(defaultPriority),
      maxAttempts: String(defaultMaxAttempts ?? '')
    });
  };

  const handleSubmit = async event => {
    event.preventDefault();
    if (!selectedAssetId || !form.operator.trim()) {
      setError('请填写处理算子名称。');
      return;
    }
    setSubmitting(true);
    try {
      await apiService.createAssetProcessingJob(selectedAssetId, buildJobPayload());
      resetJobForm();
      await Promise.all([loadJobs(), onChanged()]);
      setSummaryRefreshKey(previous => previous + 1);
      setError('');
      setExecutionResult(null);
      setBatchCreateResult(null);
      showToast?.('处理任务已进入持久化队列', 'success');
    } catch (requestError) {
      const message = requestError.message || '处理任务创建失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleBatchSubmit = async () => {
    if (!batchAssetIds.length || !form.operator.trim()) {
      setError('请先选择资产并填写处理算子名称。');
      return;
    }
    if (
      processingJobBatchCreateLimit
      && batchAssetIds.length > processingJobBatchCreateLimit
    ) {
      const message = `单次最多提交 ${processingJobBatchCreateLimit} 个处理任务。`;
      setError(message);
      showToast?.(message, 'error');
      return;
    }
    setBatchSubmitting(true);
    try {
      const result = await apiService.createAssetProcessingJobsBatch({
        asset_ids: batchAssetIds,
        ...buildJobPayload()
      });
      setBatchCreateResult(result);
      await Promise.all([loadJobs(), onChanged()]);
      setSummaryRefreshKey(previous => previous + 1);
      setError('');
      setExecutionResult(null);
      showToast?.(
        `批量提交完成：新建 ${result.created_count || 0} 个，跳过 ${result.skipped_count || 0} 个，错误 ${result.error_count || 0} 个`,
        result.error_count > 0 ? 'error' : 'success'
      );
    } catch (requestError) {
      const message = requestError.message || '批量处理任务创建失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setBatchSubmitting(false);
    }
  };

  const handleExecuteNext = async () => {
    if (!localProcessingEnabled || executing) {
      return;
    }
    setExecuting(true);
    try {
      const result = await apiService.executeNextAssetProcessingJob({
        operator_name: form.operator.trim() || undefined
      });
      setExecutionResult(normalizeExecutionResult(result, 'single'));
      await Promise.all([loadJobs(), onChanged()]);
      setSummaryRefreshKey(previous => previous + 1);
      setError('');
      if (result.status === 'idle') {
        showToast?.('暂无可由本地执行器处理的排队任务', 'info');
      } else if (result.status === 'failed') {
        const message = result.message || '本地处理任务执行失败';
        setError(message);
        showToast?.(message, 'error');
      } else {
        showToast?.('本地处理任务已完成并登记派生资产', 'success');
      }
    } catch (requestError) {
      const message = requestError.message || '本地处理任务执行失败';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setExecuting(false);
    }
  };

  const handleExecuteQueued = async () => {
    if (!localProcessingEnabled || executingQueued) {
      return;
    }
    setExecutingQueued(true);
    try {
      const result = await apiService.executeQueuedAssetProcessingJobs({
        operator_name: form.operator.trim() || undefined,
        limit: localProcessingBatchLimit || undefined,
        concurrency: localProcessingDefaultConcurrency || undefined
      });
      setExecutionResult(normalizeExecutionResult(result, 'batch'));
      await Promise.all([loadJobs(), onChanged()]);
      setSummaryRefreshKey(previous => previous + 1);
      setError('');
      if (result.status === 'idle' || result.processed_count === 0) {
        showToast?.('暂无可由本地执行器批量处理的排队任务', 'info');
      } else if (result.failed_count > 0) {
        const message = result.message || '本地批量处理队列执行完成，但存在失败任务';
        setError(message);
        showToast?.(message, 'error');
      } else {
        showToast?.(`本地批量处理已完成 ${result.completed_count || 0} 个任务`, 'success');
      }
    } catch (requestError) {
      const message = requestError.message || '本地批量处理队列执行失败';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setExecutingQueued(false);
    }
  };

  const handleRecoverExpired = async () => {
    if (recoveringExpired) return;
    setRecoveringExpired(true);
    try {
      const result = await apiService.recoverExpiredAssetProcessingJobs();
      await Promise.all([loadJobs(), onChanged()]);
      setSummaryRefreshKey(previous => previous + 1);
      setError('');
      const recoveredCount = Number(result.recovered_count || 0);
      if (recoveredCount === 0) {
        showToast?.('未发现租约已过期的处理任务', 'info');
      } else {
        showToast?.(
          `已恢复 ${recoveredCount} 个过期任务：${result.requeued_count || 0} 个重新排队，${result.failed_count || 0} 个标记失败`,
          'success'
        );
      }
    } catch (requestError) {
      const message = requestError.message || '过期处理任务恢复失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setRecoveringExpired(false);
    }
  };

  const handleRetryJob = async jobId => {
    if (retryingJobId) return;
    setRetryingJobId(jobId);
    try {
      await apiService.retryAssetProcessingJob(jobId);
      await Promise.all([loadJobs(), onChanged()]);
      setEventJobId(jobId);
      setSummaryRefreshKey(previous => previous + 1);
      setError('');
      showToast?.('失败任务已重新排队', 'success');
    } catch (requestError) {
      const message = requestError.message || '失败任务重新排队失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setRetryingJobId('');
    }
  };

  return (
    <section className="generic-asset-job-queue" aria-label="资产处理任务队列">
      <div className="generic-asset-job-queue-head">
        <div className="generic-asset-form-heading">
          <Cpu size={15} aria-hidden="true" />
          <strong>持久化处理队列</strong>
          <span>{jobs.length}</span>
        </div>
        <button type="button" className="btn-secondary" onClick={loadJobs} disabled={loading}>
          <RefreshCw size={13} className={loading ? 'spin' : ''} />
          刷新任务
        </button>
        <button
          type="button"
          className="btn-secondary"
          onClick={handleExecuteNext}
          disabled={!localProcessingEnabled || executing || executingQueued}
          title={localProcessingEnabled ? '执行下一个本地可处理任务' : '本地执行器未启用'}
        >
          {executing ? <Loader2 size={13} className="spin" /> : <Play size={13} />}
          本地执行下一个
        </button>
        <button
          type="button"
          className="btn-secondary"
          onClick={handleExecuteQueued}
          disabled={!localProcessingEnabled || executing || executingQueued}
          title={localProcessingEnabled
            ? `最多执行 ${localProcessingBatchLimit || 0} 个本地队列任务；并发 ${localProcessingDefaultConcurrency || 1}/${localProcessingMaxConcurrency || 1}；单次请求预算 ${formatDurationSeconds(localProcessingTimeBudgetSeconds)}`
            : '本地执行器未启用'}
        >
          {executingQueued ? <Loader2 size={13} className="spin" /> : <ListChecks size={13} />}
          本地执行队列
        </button>
        <button
          type="button"
          className="btn-secondary"
          onClick={handleRecoverExpired}
          disabled={recoveringExpired || executing || executingQueued}
          title="扫描租约已过期的运行中任务，并按剩余尝试次数重新排队或标记失败"
        >
          {recoveringExpired
            ? <Loader2 size={13} className="spin" />
            : <RotateCcw size={13} />}
          恢复过期任务
        </button>
      </div>

      <form className="generic-asset-job-form" onSubmit={handleSubmit}>
        <label>
          <span>处理算子</span>
          {allowUnregistered ? (
            <>
              <input
                name="operator"
                value={form.operator}
                onChange={updateOperator}
                list="generic-processing-operator-options"
                placeholder="选择或输入自定义算子"
              />
              <datalist id="generic-processing-operator-options">
                {operators.map(operator => (
                  <option key={operator.name} value={operator.name}>
                    {operator.label}
                  </option>
                ))}
              </datalist>
            </>
          ) : (
            <select name="operator" value={form.operator} onChange={updateOperator}>
              <option value="">选择已登记算子</option>
              {operators.map(operator => (
                <option key={operator.name} value={operator.name}>
                  {operator.label} · {operator.version}
                </option>
              ))}
            </select>
          )}
        </label>
        <label>
          <span>版本</span>
          <input name="version" value={form.version} onChange={updateField} placeholder="1.0" />
        </label>
        <label>
          <span>优先级</span>
          <input
            name="priority"
            type="number"
            min={capabilities?.processing_jobs?.min_priority ?? -100}
            max={capabilities?.processing_jobs?.max_priority ?? 100}
            value={form.priority}
            onChange={updateField}
          />
        </label>
        <label>
          <span>最大尝试次数</span>
          <input
            name="maxAttempts"
            type="number"
            min={capabilities?.processing_jobs?.min_max_attempts}
            max={capabilities?.processing_jobs?.max_max_attempts}
            value={form.maxAttempts}
            onChange={updateField}
          />
        </label>
        <label className="generic-asset-job-parameters">
          <span>参数 JSON</span>
          <textarea name="parameters" value={form.parameters} onChange={updateField} rows={2} spellCheck="false" />
        </label>
        <div className="generic-asset-job-actions">
          <button type="submit" className="btn-premium-action" disabled={submitting || !selectedAssetId}>
            {submitting ? <Loader2 size={14} className="spin" /> : <Send size={14} />}
            提交任务
          </button>
          <button
            type="button"
            className="btn-secondary"
            onClick={handleBatchSubmit}
            disabled={batchSubmitting || batchAssetIds.length === 0}
            title={
              batchAssetIds.length > 0
                ? `为已选 ${batchAssetIds.length} 个资产批量提交同一处理任务`
                : '请先在左侧资产列表勾选要批量处理的资产'
            }
          >
            {batchSubmitting ? <Loader2 size={14} className="spin" /> : <ListChecks size={14} />}
            批量提交任务 ({batchAssetIds.length})
          </button>
        </div>
      </form>

      {batchCreateResult && (
        <div className="generic-asset-batch-job-result">
          <div>
            <strong>批量入队结果</strong>
            <span>{batchCreateResult.status || 'unknown'}</span>
          </div>
          <div className="generic-asset-batch-job-result-metrics">
            <span>
              <strong>{batchCreateResult.created_count || 0}</strong>
              新建
            </span>
            <span>
              <strong>{batchCreateResult.skipped_count || 0}</strong>
              跳过
            </span>
            <span>
              <strong>{batchCreateResult.error_count || 0}</strong>
              错误
            </span>
          </div>
          {(batchCreateResult.skipped || []).length > 0 && (
            <small>
              已跳过 {(batchCreateResult.skipped || []).length} 个已有活跃任务的资产。
            </small>
          )}
        </div>
      )}

      {selectedOperator && (
        <div className="generic-asset-operator-summary">
          <span>{selectedOperator.category}</span>
          <strong>{selectedOperator.label}</strong>
          <em>{selectedOperator.description || '该算子未提供补充说明。'}</em>
          <code>
            {selectedOperator.input_modalities.join(', ')}
            {' → '}
            {selectedOperator.output_modalities.join(', ')}
          </code>
        </div>
      )}

      {executionResult && (
        <div className={`generic-asset-processing-result is-${executionResult.status}`}>
          <div className="generic-asset-processing-result-head">
            <span>{executionResult.mode === 'batch' ? '最近批量执行结果' : '最近本地执行结果'}</span>
            <strong>{executionResult.status || 'unknown'}</strong>
          </div>
          <div className="generic-asset-processing-result-metrics">
            <span>
              <strong>{executionResult.processed_count}</strong>
              已处理
            </span>
            <span>
              <strong>{executionResult.completed_count}</strong>
              已完成
            </span>
            <span>
              <strong>{executionResult.failed_count}</strong>
              失败
            </span>
            {executionResult.mode === 'batch' && executionResult.stop_reason && (
              <span>
                <strong>{STOP_REASON_LABELS[executionResult.stop_reason] || executionResult.stop_reason}</strong>
                停止原因
              </span>
            )}
            {executionResult.mode === 'batch' && executionResult.concurrency !== undefined && (
              <span>
                <strong>{executionResult.concurrency}</strong>
                并发
              </span>
            )}
            {executionResult.mode === 'batch' && executionResult.elapsed_seconds !== undefined && (
              <span>
                <strong>{formatDurationSeconds(executionResult.elapsed_seconds)}</strong>
                本次耗时
              </span>
            )}
          </div>
          {executionResult.message && (
            <p className="generic-asset-processing-result-message">
              {executionResult.message}
            </p>
          )}
          {executionResultItems.length > 0 && (
            <div className="generic-asset-processing-result-items">
              {executionResultItems.map(item => {
                const metricRows = buildProcessingMetricRows(item.job?.metrics);
                const outputAssets = buildOutputAssets(item);
                const outputDescription = describeOutputAssets(outputAssets);
                return (
                  <div
                    className={`generic-asset-processing-result-item is-${item.status || item.job?.status}`}
                    key={
                      item.job?.job_id
                      || outputAssets.map(asset => asset.asset_id || asset.name).join('-')
                      || item.message
                    }
                  >
                    <div>
                      <strong>{item.job?.operator_name || 'local_processing'}</strong>
                      <span>{item.job?.status || item.status}</span>
                    </div>
                    <code>{item.job?.job_id || 'no-job-id'}</code>
                    <span>
                      {outputDescription
                        ? outputDescription
                        : item.message || '未生成派生资产'}
                    </span>
                    {outputAssets.length > 1 && (
                      <div className="generic-asset-processing-output-assets">
                        {outputAssets.slice(0, 6).map(asset => (
                          <code key={asset.asset_id || asset.name}>
                            {asset.asset_id || asset.name}
                          </code>
                        ))}
                        {outputAssets.length > 6 && (
                          <small>+{outputAssets.length - 6}</small>
                        )}
                      </div>
                    )}
                    {metricRows.length > 0 && (
                      <div className="generic-asset-processing-quality-metrics">
                        {metricRows.map(metric => (
                          <span key={metric.key}>
                            <small>{metric.label}</small>
                            <strong>{metric.value}</strong>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      <ProcessingJobSummaryPanel
        selectedModality={selectedModality}
        workspaceId={workspaceId}
        refreshKey={summaryRefreshKey}
      />

      <ProcessingWorkerStatusPanel
        selectedModality={selectedModality}
        operatorName={form.operator}
      />

      <ProcessingJobEventTimeline
        jobId={eventJobId}
        refreshKey={summaryRefreshKey}
      />

      {error && <span className="generic-asset-job-error">{error}</span>}

      <div className="generic-asset-job-list">
        {jobs.length === 0 ? (
          <span className="generic-asset-empty">当前资产暂无处理任务。</span>
        ) : jobs.slice(0, 8).map(job => (
          <div className={`generic-asset-job-item is-${job.status}`} key={job.job_id}>
            <div>
              <strong>{job.operator_name}</strong>
              <span>{job.operator_version || '未声明版本'}</span>
            </div>
            <span>{job.status}</span>
            <span className="generic-asset-job-attempts">
              尝试 {job.attempt_count}/{job.max_attempts}
            </span>
            <code>{job.worker_id || '等待工作器领取'}</code>
            <time dateTime={job.lease_expires_at || undefined}>
              {job.lease_expires_at
                ? `租约至 ${new Date(job.lease_expires_at).toLocaleTimeString()}`
                : '无活动租约'}
            </time>
            <button
              type="button"
              className={`generic-asset-job-event-button ${job.job_id === eventJobId ? 'is-active' : ''}`}
              onClick={() => setEventJobId(job.job_id)}
              aria-pressed={job.job_id === eventJobId}
            >
              事件
            </button>
            {job.status === 'failed' && (
              <button
                type="button"
                className="generic-asset-job-retry-button"
                onClick={() => handleRetryJob(job.job_id)}
                disabled={Boolean(retryingJobId)}
              >
                {retryingJobId === job.job_id
                  ? <Loader2 size={12} className="spin" />
                  : <RotateCcw size={12} />}
                重新排队
              </button>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
