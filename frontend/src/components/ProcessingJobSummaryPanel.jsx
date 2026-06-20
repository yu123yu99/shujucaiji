import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Gauge, RefreshCw } from 'lucide-react';

import { apiService } from '../services/api';


const DEFAULT_SUMMARY = {
  queued_count: 0,
  running_count: 0,
  failed_count: 0,
  stale_running_count: 0,
  oldest_queued_age_seconds: 0,
  online_worker_count: 0,
  registered_worker_count: 0,
  covered_queued_count: 0,
  uncovered_queued_count: 0,
  coverage_gaps: [],
  queued_operator_counts: []
};

const formatWaitAge = seconds => {
  const value = Number(seconds || 0);
  if (value < 60) return `${value}s`;
  if (value < 3600) return `${Math.floor(value / 60)}m`;
  return `${Math.floor(value / 3600)}h ${Math.floor((value % 3600) / 60)}m`;
};


export default function ProcessingJobSummaryPanel({
  selectedModality,
  workspaceId = '',
  refreshKey = 0
}) {
  const [summary, setSummary] = useState(DEFAULT_SUMMARY);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const loadSummary = useCallback(async () => {
    setLoading(true);
    try {
      const response = await apiService.getAssetProcessingJobSummary({
        workspace_id: workspaceId
      });
      setSummary({ ...DEFAULT_SUMMARY, ...response });
      setError('');
    } catch (requestError) {
      setError(requestError.message || '处理队列摘要读取失败。');
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    loadSummary();
  }, [loadSummary, refreshKey]);

  const visibleCoverageGaps = useMemo(() => {
    const gaps = summary.coverage_gaps || [];
    if (!selectedModality) return gaps;
    return gaps.filter(item => item.modality === selectedModality);
  }, [selectedModality, summary.coverage_gaps]);

  const hasRisk = summary.stale_running_count > 0 || summary.uncovered_queued_count > 0;

  return (
    <section
      className={`processing-job-summary-panel${hasRisk ? ' has-risk' : ''}`}
      aria-label="处理队列调度摘要"
    >
      <div className="processing-job-summary-head">
        <span>
          <Gauge size={14} aria-hidden="true" />
          队列摘要
        </span>
        <button type="button" className="btn-secondary" onClick={loadSummary} disabled={loading}>
          <RefreshCw size={13} className={loading ? 'spin' : ''} />
          刷新
        </button>
      </div>

      <div className="processing-job-summary-metrics">
        <span>
          <strong>{summary.queued_count}</strong>
          待处理
        </span>
        <span>
          <strong>{summary.running_count}</strong>
          运行中
        </span>
        <span>
          <strong>{summary.failed_count}</strong>
          失败
        </span>
        <span>
          <strong>{summary.stale_running_count}</strong>
          过期租约
        </span>
        <span>
          <strong>{formatWaitAge(summary.oldest_queued_age_seconds)}</strong>
          最长等待
        </span>
        <span>
          <strong>{summary.online_worker_count}/{summary.registered_worker_count}</strong>
          在线 worker
        </span>
      </div>

      <div className="processing-job-summary-coverage">
        <span>
          覆盖 {summary.covered_queued_count} / 缺口 {summary.uncovered_queued_count}
        </span>
        {visibleCoverageGaps.length > 0 ? (
          <div className="processing-job-summary-gaps">
            {visibleCoverageGaps.map(item => (
              <em key={`${item.operator_name}:${item.modality}`}>
                <AlertTriangle size={12} aria-hidden="true" />
                {item.operator_name} · {item.modality} · {item.queued_count}
              </em>
            ))}
          </div>
        ) : (
          <small>当前视图暂无未覆盖的排队算子。</small>
        )}
      </div>

      {error && <em className="processing-job-summary-error">{error}</em>}
    </section>
  );
}
