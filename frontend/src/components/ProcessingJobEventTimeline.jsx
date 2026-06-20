import { useCallback, useEffect, useMemo, useState } from 'react';
import { Clock3, RefreshCw } from 'lucide-react';

import { apiService } from '../services/api';


const EMPTY_EVENT_RESPONSE = {
  items: [],
  count: 0,
  limit: 0
};

const EVENT_LABELS = {
  queued: '已入队',
  claimed: '已领取',
  heartbeat: '租约续期',
  completed: '已完成',
  failed: '已失败',
  manual_retry_queued: '已重新排队',
  lease_expired_requeued: '租约过期重排',
  lease_expired_failed: '租约过期失败'
};

const DETAILS_DISPLAY_LIMIT = 6;

function formatEventTime(value) {
  if (!value) {
    return '未记录';
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString();
}

function formatDetailValue(value) {
  if (value === null || value === undefined || value === '') {
    return '—';
  }
  if (typeof value === 'object') {
    return JSON.stringify(value);
  }
  return String(value);
}

function buildDetailPairs(details = {}) {
  if (!details || Array.isArray(details) || typeof details !== 'object') {
    return [];
  }
  return Object.entries(details).slice(0, DETAILS_DISPLAY_LIMIT);
}

export default function ProcessingJobEventTimeline({
  jobId,
  refreshKey = 0
}) {
  const [events, setEvents] = useState(EMPTY_EVENT_RESPONSE);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const loadEvents = useCallback(async () => {
    if (!jobId) {
      setEvents(EMPTY_EVENT_RESPONSE);
      setError('');
      return;
    }
    setLoading(true);
    try {
      const response = await apiService.getAssetProcessingJobEvents(jobId);
      setEvents({
        ...EMPTY_EVENT_RESPONSE,
        ...response,
        items: response.items || []
      });
      setError('');
    } catch (requestError) {
      setError(requestError.message || '处理任务事件读取失败。');
    } finally {
      setLoading(false);
    }
  }, [jobId]);

  useEffect(() => {
    loadEvents();
  }, [loadEvents, refreshKey]);

  const latestEvent = useMemo(
    () => events.items[events.items.length - 1] || null,
    [events.items]
  );

  return (
    <section className="processing-job-event-timeline" aria-label="处理任务事件时间线">
      <div className="processing-job-event-head">
        <div>
          <span>事件审计</span>
          <strong>{jobId || '未选择任务'}</strong>
        </div>
        <button type="button" className="btn-secondary" onClick={loadEvents} disabled={loading || !jobId}>
          <RefreshCw size={13} className={loading ? 'spin' : ''} />
          刷新事件
        </button>
      </div>

      {latestEvent && (
        <div className="processing-job-event-current">
          <Clock3 size={13} aria-hidden="true" />
          <span>最近状态：{EVENT_LABELS[latestEvent.event_type] || latestEvent.event_type}</span>
          <time dateTime={latestEvent.created_at || undefined}>
            {formatEventTime(latestEvent.created_at)}
          </time>
        </div>
      )}

      {error && <span className="processing-job-event-error">{error}</span>}

      <div className="processing-job-event-list">
        {!jobId ? (
          <span className="processing-job-event-empty">选择一个处理任务后即可查看完整事件链路。</span>
        ) : events.items.length === 0 ? (
          <span className="processing-job-event-empty">该任务暂未记录事件。</span>
        ) : events.items.map(event => {
          const detailPairs = buildDetailPairs(event.details);
          return (
            <article className={`processing-job-event-item is-${event.event_type}`} key={event.event_id}>
              <div className="processing-job-event-dot" aria-hidden="true" />
              <div className="processing-job-event-main">
                <div className="processing-job-event-title">
                  <strong>{EVENT_LABELS[event.event_type] || event.event_type}</strong>
                  <code>{event.event_type}</code>
                </div>
                <p>{event.message || event.worker_id || event.job_id}</p>
                {detailPairs.length > 0 && (
                  <dl className="processing-job-event-details">
                    {detailPairs.map(([key, value]) => (
                      <div key={key}>
                        <dt>{key}</dt>
                        <dd>{formatDetailValue(value)}</dd>
                      </div>
                    ))}
                  </dl>
                )}
              </div>
              <time className="processing-job-event-time" dateTime={event.created_at || undefined}>
                {formatEventTime(event.created_at)}
              </time>
            </article>
          );
        })}
      </div>
    </section>
  );
}
