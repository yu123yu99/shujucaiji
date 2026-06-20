import { useCallback, useEffect, useMemo, useState } from 'react';
import { Cpu, ListChecks, Loader2, Play, RefreshCw, Send } from 'lucide-react';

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


export default function GenericAssetJobQueue({
  selectedAssetId,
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
  const [executing, setExecuting] = useState(false);
  const [executingQueued, setExecutingQueued] = useState(false);
  const [executionResult, setExecutionResult] = useState(null);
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

  const handleSubmit = async event => {
    event.preventDefault();
    if (!selectedAssetId || !form.operator.trim()) {
      setError('请填写处理算子名称。');
      return;
    }
    setSubmitting(true);
    try {
      const parameters = parseParameters(form.parameters);
      const maxAttempts = Number.parseInt(form.maxAttempts, 10);
      await apiService.createAssetProcessingJob(selectedAssetId, {
        operation: {
          name: form.operator.trim(),
          version: form.version.trim() || null,
          parameters,
          metrics: {}
        },
        priority: Number.parseInt(form.priority, 10),
        ...(Number.isInteger(maxAttempts) ? { max_attempts: maxAttempts } : {})
      });
      setForm({
        ...DEFAULT_FORM,
        priority: String(defaultPriority),
        maxAttempts: String(defaultMaxAttempts ?? '')
      });
      await Promise.all([loadJobs(), onChanged()]);
      setSummaryRefreshKey(previous => previous + 1);
      setError('');
      setExecutionResult(null);
      showToast?.('处理任务已进入持久化队列', 'success');
    } catch (requestError) {
      const message = requestError.message || '处理任务创建失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setSubmitting(false);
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
        limit: localProcessingBatchLimit || undefined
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
          title={localProcessingEnabled ? `最多执行 ${localProcessingBatchLimit || 0} 个本地队列任务` : '本地执行器未启用'}
        >
          {executingQueued ? <Loader2 size={13} className="spin" /> : <ListChecks size={13} />}
          本地执行队列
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
        <button type="submit" className="btn-premium-action" disabled={submitting || !selectedAssetId}>
          {submitting ? <Loader2 size={14} className="spin" /> : <Send size={14} />}
          提交任务
        </button>
      </form>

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
                return (
                  <div
                    className={`generic-asset-processing-result-item is-${item.status || item.job?.status}`}
                    key={item.job?.job_id || item.output_asset?.asset_id || item.message}
                  >
                    <div>
                      <strong>{item.job?.operator_name || 'local_processing'}</strong>
                      <span>{item.job?.status || item.status}</span>
                    </div>
                    <code>{item.job?.job_id || 'no-job-id'}</code>
                    <span>
                      {item.output_asset
                        ? `派生资产 ${item.output_asset.asset_id || item.output_asset.name}`
                        : item.message || '未生成派生资产'}
                    </span>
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
          </div>
        ))}
      </div>
    </section>
  );
}
