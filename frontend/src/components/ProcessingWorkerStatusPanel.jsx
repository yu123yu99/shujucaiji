import { useCallback, useEffect, useState } from 'react';
import { Activity, RefreshCw } from 'lucide-react';

import { apiService } from '../services/api';


export default function ProcessingWorkerStatusPanel({
  selectedModality,
  operatorName
}) {
  const [summary, setSummary] = useState({
    items: [],
    online_count: 0,
    offline_count: 0,
    count: 0,
    require_registered_workers: false
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const loadWorkers = useCallback(async () => {
    setLoading(true);
    try {
      const response = await apiService.getProcessingWorkers({
        modality: selectedModality,
        operator_name: operatorName
      });
      setSummary({
        items: response.items || [],
        online_count: response.online_count || 0,
        offline_count: response.offline_count || 0,
        count: response.count || 0,
        require_registered_workers: Boolean(response.require_registered_workers)
      });
      setError('');
    } catch (requestError) {
      setError(requestError.message || '处理器状态读取失败。');
    } finally {
      setLoading(false);
    }
  }, [operatorName, selectedModality]);

  useEffect(() => {
    loadWorkers();
  }, [loadWorkers]);

  return (
    <section className="processing-worker-status-panel" aria-label="处理器在线状态">
      <div className="processing-worker-status-head">
        <span>
          <Activity size={14} aria-hidden="true" />
          Worker 状态
        </span>
        <button type="button" className="btn-secondary" onClick={loadWorkers} disabled={loading}>
          <RefreshCw size={13} className={loading ? 'spin' : ''} />
          刷新
        </button>
      </div>
      <div className="processing-worker-status-metrics">
        <strong>{summary.online_count}</strong>
        <span>在线</span>
        <strong>{summary.offline_count}</strong>
        <span>离线</span>
        <strong>{summary.count}</strong>
        <span>匹配</span>
      </div>
      <small>
        {summary.require_registered_workers
          ? '当前启用注册 worker 调度约束。'
          : '当前允许未注册 worker 兼容领取。'}
      </small>
      {summary.items.length > 0 && (
        <div className="processing-worker-status-list">
          {summary.items.slice(0, 4).map(worker => (
            <span className={`is-${worker.status}`} key={worker.worker_id}>
              {worker.display_name || worker.worker_id}
              {worker.active_job_id ? ` · ${worker.active_job_id}` : ''}
            </span>
          ))}
        </div>
      )}
      {error && <em>{error}</em>}
    </section>
  );
}
