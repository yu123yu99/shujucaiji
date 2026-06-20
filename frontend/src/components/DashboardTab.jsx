import { useState, useEffect, useRef, useCallback } from 'react';
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Clock3,
  Database,
  Image as ImageIcon,
  RefreshCw,
  Server,
  ShieldCheck,
  Video,
  Cpu
} from 'lucide-react';
import { apiService } from '../services/api';
import { WORKFLOW_TARGET_STORAGE_KEY, persistWorkflowTarget } from '../utils/workflowTargets';
import AssetCatalogPanel from './AssetCatalogPanel';

const EMPTY_STATS = {
  totalImages: 0,
  labeledImages: 0,
  unlabeledImages: 0,
  processingImages: 0,
  videoTasks: 0,
  modelsCount: 0,
  classDistribution: {}
};

const WORKSPACE_LIFECYCLE_STAGE_LABELS = {
  collection: '数据采集',
  data_quality: '数据质量',
  processing: '处理加工',
  annotation: '人工/AI 标注',
  dataset_versions: '版本固化',
  exports: '导出产物',
  training_prep: '训练准备'
};

const WORKSPACE_LIFECYCLE_STATUS_LABELS = {
  ready: '就绪',
  active: '运行中',
  attention: '需处理',
  blocked: '阻塞',
  empty: '空'
};

const WORKSPACE_LIFECYCLE_ACTION_FALLBACKS = {
  collect_data: '采集数据',
  scan_data_quality: '扫描数据完整性',
  repair_missing_files: '修复缺失文件',
  annotate_data: '补充标注',
  create_dataset_version: '固化数据集版本',
  handoff_training_package: '交付训练数据包'
};

const TRAINING_PREPARATION_STALE_REASON_LABELS = {
  not_cached: '首次生成快照',
  invalid_cache: '缓存格式异常',
  source_changed: '数据或配置已更新',
  missing_generated_at: '缺少生成时间',
  ttl_expired: '快照已过期'
};

function safeArray(value) {
  return Array.isArray(value) ? value : [];
}

function formatNumber(value) {
  return Number(value || 0).toLocaleString();
}

function formatIntegrityTimestamp(value) {
  if (!value) return '尚未完成扫描';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return parsed.toLocaleString();
}

function formatPreparationTimestamp(value) {
  if (!value) return '尚未生成快照';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return parsed.toLocaleString();
}

function getLifecycleStatusClass(status) {
  const normalizedStatus = String(status || 'unknown').toLowerCase();
  return `dashboard-lifecycle-status dashboard-lifecycle-status-${normalizedStatus}`;
}

function getWorkflowStepClass(stage) {
  return [
    'dashboard-workflow-step',
    stage.complete ? 'is-complete' : '',
    stage.current ? 'is-current' : '',
    stage.blocked ? 'is-blocked' : '',
    stage.locked_by_prior_stage ? 'is-locked' : '',
    stage.intrinsic_complete && !stage.complete ? 'is-staged' : ''
  ].filter(Boolean).join(' ');
}

function getStageMetricSummary(stage) {
  const metrics = stage?.metrics || {};
  switch (stage?.key) {
    case 'collection':
      return `${formatNumber(metrics.image_count)} 图像 · ${formatNumber(metrics.video_task_count)} 视频任务`;
    case 'data_quality':
      return `${formatNumber(metrics.missing_file_count)} 文件缺失 · ${formatNumber(metrics.inaccessible_file_count)} 不可访问 · ${formatNumber(metrics.file_backed_asset_count)} 本地文件资产`;
    case 'processing':
      return `${formatNumber(metrics.processing_image_count)} 图像处理中 · ${formatNumber(metrics.active_video_task_count)} 视频任务活跃`;
    case 'annotation':
      return `${formatNumber(metrics.labeled_image_count)} 已标注 · 覆盖率 ${formatNumber(metrics.coverage_percent)}%`;
    case 'dataset_versions':
      return `${formatNumber(metrics.version_count)} 版本 · ${formatNumber(metrics.ready_count)} 可交付`;
    case 'exports':
      return `${formatNumber(metrics.existing_count)} 导出可用 · ${formatNumber(metrics.missing_count)} 缺失`;
    case 'training_prep':
      return `${formatNumber(metrics.ready_training_input_count)} 个训练输入就绪`;
    default:
      return '等待后端汇总指标';
  }
}

function getLifecycleActionLabel(action) {
  return action?.label || WORKSPACE_LIFECYCLE_ACTION_FALLBACKS[action?.key] || '查看下一步';
}

function getWorkflowActionCtaLabel(action) {
  return action?.cta_label || '前往下一步';
}

function persistWorkflowActionTarget(action) {
  return Boolean(WORKFLOW_TARGET_STORAGE_KEY) && persistWorkflowTarget(action);
}

function getTrainingPreparationStaleReasonLabel(reason) {
  return TRAINING_PREPARATION_STALE_REASON_LABELS[reason] || reason;
}

function StatCard({ title, value, subtitle, Icon, tone = 'var(--accent-color)' }) {
  return (
    <div className="glass-panel bento-item dashboard-card flex-column justify-between" style={{ padding: '22px', minHeight: '150px' }}>
      <div className="flex-row justify-between align-center">
        <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em', fontWeight: 700 }}>
          {title}
        </span>
        <Icon size={18} color={tone} strokeWidth={2.3} aria-hidden="true" />
      </div>
      <div style={{ fontSize: '2.35rem', fontWeight: 700, color: 'var(--text-primary)', fontFamily: 'Outfit, sans-serif', lineHeight: 1 }}>
        <span className="odometer-val">{value}</span>
      </div>
      <span style={{ fontSize: '0.72rem', color: 'var(--text-secondary)', lineHeight: 1.4 }}>
        {subtitle}
      </span>
    </div>
  );
}

function LoadingSkeleton() {
  return (
    <div className="dashboard-tab-container flex-column gap-20">
      <div className="glass-panel shimmer-placeholder" style={{ padding: '24px', minHeight: '128px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '20px' }}>
        <div className="flex-column gap-10">
          <span style={{ color: 'var(--accent-color)', fontSize: '0.82rem', fontFamily: 'monospace', letterSpacing: 0 }}>
            正在同步实时数据...
          </span>
          <span style={{ color: 'var(--text-muted)', fontSize: '0.78rem' }}>
            正在读取图片、视频、模型、队列与系统状态。
          </span>
        </div>
        <Database size={28} color="var(--accent-color)" strokeWidth={2.2} aria-hidden="true" />
      </div>
      <div className="dashboard-bento-grid" style={{ display: 'grid', gridTemplateColumns: 'repeat(12, 1fr)', gap: '20px' }}>
        {[1, 2, 3, 4].map(item => (
          <div
            key={item}
            className="glass-panel shimmer-placeholder"
            style={{ gridColumn: 'span 3', minHeight: '150px', borderRadius: '12px' }}
          />
        ))}
      </div>
    </div>
  );
}

export default function DashboardTab({ showToast, onNavigate }) {
  const [loading, setLoading] = useState(true);
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);
  const [stats, setStats] = useState(EMPTY_STATS);
  const [workers, setWorkers] = useState([]);
  const [systemStatus, setSystemStatus] = useState(null);
  const [workspaceLifecycle, setWorkspaceLifecycle] = useState(null);
  const [trainingPreparation, setTrainingPreparation] = useState(null);
  const [trainingPreparationRefreshing, setTrainingPreparationRefreshing] = useState(false);
  const [storageIntegrityScanning, setStorageIntegrityScanning] = useState(false);
  const containerRef = useRef(null);

  const loadDashboardData = useCallback(async () => {
    setLoading(true);

    const [
      imagesResult,
      videoTasksResult,
      modelsResult,
      classDistributionResult,
      workersResult,
      systemStatusResult,
      workspaceLifecycleResult,
      trainingPreparationResult
    ] = await Promise.allSettled([
      apiService.getImages(),
      apiService.getVideoTasks(),
      apiService.getModels(),
      apiService.getDatasetClassDistribution('detection'),
      apiService.getCeleryWorkers(),
      apiService.getSystemStatus(),
      apiService.getWorkspaceLifecycleSummary(),
      apiService.getTrainingPreparationSummary()
    ]);

    if (imagesResult.status === 'rejected' && showToast) {
      showToast('大盘数据同步异常，已降级离线回显', 'warning');
    }

    const images = imagesResult.status === 'fulfilled' ? safeArray(imagesResult.value) : [];
    const videoTasks = videoTasksResult.status === 'fulfilled' ? safeArray(videoTasksResult.value) : [];
    const models = modelsResult.status === 'fulfilled' ? safeArray(modelsResult.value) : [];
    const classDistribution = classDistributionResult.status === 'fulfilled'
      ? classDistributionResult.value?.distribution || {}
      : {};

    let labeledImages = 0;
    let processingImages = 0;

    images.forEach(image => {
      if (image.status === 'labeled') {
        labeledImages += 1;
      } else if (image.status === 'processing') {
        processingImages += 1;
      }
    });

    setStats({
      totalImages: images.length,
      labeledImages,
      unlabeledImages: Math.max(images.length - labeledImages - processingImages, 0),
      processingImages,
      videoTasks: videoTasks.length,
      modelsCount: models.length,
      classDistribution
    });

    setWorkers(workersResult.status === 'fulfilled' ? safeArray(workersResult.value) : []);
    setSystemStatus(systemStatusResult.status === 'fulfilled' ? systemStatusResult.value : null);
    setWorkspaceLifecycle(workspaceLifecycleResult.status === 'fulfilled' ? workspaceLifecycleResult.value : null);
    setTrainingPreparation(trainingPreparationResult.status === 'fulfilled' ? trainingPreparationResult.value : null);
    setHasLoadedOnce(true);
    setLoading(false);
  }, [showToast]);

  const handleStorageIntegrityScan = useCallback(async () => {
    setStorageIntegrityScanning(true);
    try {
      const scan = await apiService.startStorageIntegrityScan();
      await apiService.getStorageIntegrityStatus();
      if (showToast) {
        showToast(
          scan?.reused ? '已有完整性扫描正在运行' : '存储完整性扫描已启动',
          'success'
        );
      }
      await loadDashboardData();
    } catch (error) {
      if (showToast) {
        showToast(error.message || '启动存储完整性扫描失败', 'error');
      }
    } finally {
      setStorageIntegrityScanning(false);
    }
  }, [loadDashboardData, showToast]);

  const handleRefreshTrainingPreparation = useCallback(async () => {
    setTrainingPreparationRefreshing(true);
    try {
      const refreshed = await apiService.refreshTrainingPreparationSummary();
      setTrainingPreparation(refreshed);
      if (showToast) {
        showToast('训练准备快照已刷新', 'success');
      }
    } catch (error) {
      if (showToast) {
        showToast(error.message || '刷新训练准备快照失败', 'error');
      }
    } finally {
      setTrainingPreparationRefreshing(false);
    }
  }, [showToast]);

  useEffect(() => {
    loadDashboardData();
    const interval = setInterval(loadDashboardData, 10000);
    return () => clearInterval(interval);
  }, [loadDashboardData]);

  const labeledPercent = stats.totalImages > 0
    ? Math.round((stats.labeledImages / stats.totalImages) * 100)
    : 0;
  const classEntries = Object.entries(stats.classDistribution);
  const maxClassCount = Math.max(...classEntries.map(([, value]) => Number(value) || 0), 1);
  const rateLimiterEnabled = Boolean(systemStatus?.rate_limiter?.enabled);
  const circuitBreakers = Object.entries(systemStatus?.circuit_breakers || {});
  const workerStartCommand = systemStatus?.worker_start_command || '请在 config.yaml 配置 celery.worker_start_command';
  const lifecycleStages = safeArray(workspaceLifecycle?.stages);
  const workflowProgress = workspaceLifecycle?.workflow_progress;
  const workflowProgressStages = safeArray(workflowProgress?.stages);
  const workflowProgressNextAction = workflowProgress?.next_action;
  const lifecycleNextAction = workflowProgressNextAction || safeArray(workspaceLifecycle?.next_actions)[0];
  const lifecycleSummary = workspaceLifecycle?.summary || {};
  const lifecycleReadyForTraining = Boolean(lifecycleSummary.ready_for_training);
  const trainingPrepNextAction = safeArray(trainingPreparation?.next_actions)[0];
  const trainingPrepTasks = safeArray(trainingPreparation?.tasks);
  const trainingPrepExports = safeArray(trainingPreparation?.export_formats);
  const trainingPrepStaleReasons = safeArray(trainingPreparation?.snapshot?.stale_reasons);
  const trainingPrepRefreshReasonLabels = trainingPrepStaleReasons
    .map(getTrainingPreparationStaleReasonLabel)
    .filter(Boolean);

  const handleWorkflowActionClick = useCallback((action) => {
    if (!action?.target_tab || typeof onNavigate !== 'function') {
      return;
    }
    persistWorkflowActionTarget(action);
    onNavigate(action.target_tab);
    if (showToast) {
      showToast(`${getWorkflowActionCtaLabel(action)}：已进入对应工作区`, 'info');
    }
  }, [onNavigate, showToast]);

  if (loading && !hasLoadedOnce) {
    return <LoadingSkeleton />;
  }

  return (
    <div ref={containerRef} className="dashboard-tab-container flex-column gap-20">
      <div className="dashboard-bento-grid" style={{ display: 'grid', gridTemplateColumns: 'repeat(12, 1fr)', gap: '20px' }}>
        <div className="dashboard-card" style={{ gridColumn: 'span 4' }}>
          <StatCard
            title="标注覆盖率"
            value={`${labeledPercent}%`}
            subtitle={`已标注 ${stats.labeledImages} / 总量 ${stats.totalImages}`}
            Icon={CheckCircle2}
            tone="var(--accent-color)"
          />
        </div>

        <div className="dashboard-card" style={{ gridColumn: 'span 4' }}>
          <StatCard
            title="已采集图像"
            value={stats.totalImages}
            subtitle={`未标注 ${stats.unlabeledImages}，处理中 ${stats.processingImages}`}
            Icon={ImageIcon}
            tone="var(--cyber-green)"
          />
        </div>

        <div className="dashboard-card" style={{ gridColumn: 'span 2' }}>
          <StatCard
            title="视频任务"
            value={stats.videoTasks}
            subtitle="离线切片与转码队列"
            Icon={Video}
            tone="#60a5fa"
          />
        </div>

        <div className="dashboard-card" style={{ gridColumn: 'span 2' }}>
          <StatCard
            title="模型权重"
            value={stats.modelsCount}
            subtitle="预标注与推理资产"
            Icon={Cpu}
            tone="var(--cyber-gold)"
          />
        </div>

        <section
          className="glass-panel bento-item dashboard-card dashboard-lifecycle-panel"
          style={{ gridColumn: 'span 12' }}
          aria-label="数据生产线生命周期总览"
        >
          <div className="dashboard-lifecycle-header">
            <div className="dashboard-lifecycle-title-block">
              <span className="dashboard-lifecycle-kicker">Workspace Lifecycle</span>
              <h3>
                <Database size={17} strokeWidth={2.4} aria-hidden="true" />
                数据生产线生命周期
              </h3>
              <p>从采集、处理、标注、版本固化到训练准备，按真实后端状态汇总。</p>
            </div>
            <span className={getLifecycleStatusClass(lifecycleReadyForTraining ? 'ready' : 'blocked')}>
              {lifecycleReadyForTraining ? '训练就绪' : '仍需准备'}
            </span>
          </div>

          {workspaceLifecycle ? (
            <>
              {workflowProgress && (
                <div className="dashboard-workflow-progress">
                  <div className="dashboard-workflow-progress-head">
                    <div>
                      <span>平台主流程</span>
                      <strong>{formatNumber(workflowProgress?.completion_percent)}%</strong>
                    </div>
                    <p>
                      当前阶段：
                      <em>{workflowProgress?.current_stage_label || workflowProgress?.current_stage_key || '等待同步'}</em>
                    </p>
                  </div>
                  <div className="dashboard-workflow-progress-bar" aria-hidden="true">
                    <span
                      style={{
                        width: `${Math.max(0, Math.min(100, Number(workflowProgress?.completion_percent || 0)))}%`
                      }}
                    />
                  </div>
                  <div className="dashboard-workflow-step-row">
                    {workflowProgressStages.map(stage => (
                      <div key={stage.key} className={getWorkflowStepClass(stage)}>
                        <span>{stage.label || WORKSPACE_LIFECYCLE_STAGE_LABELS[stage.key] || stage.key}</span>
                        <em>
                          {stage.complete
                            ? '已完成'
                            : stage.locked_by_prior_stage
                              ? (stage.intrinsic_complete ? '待复核' : '待前序')
                              : stage.blocked
                                ? '需处理'
                                : stage.current
                                  ? '当前'
                                  : '待开始'}
                        </em>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="dashboard-lifecycle-summary">
                <div>
                  <span>资产总量</span>
                  <strong>{formatNumber(lifecycleSummary.total_assets)}</strong>
                </div>
                <div>
                  <span>标注覆盖</span>
                  <strong>{formatNumber(lifecycleSummary.annotation_coverage_percent)}%</strong>
                </div>
                <div>
                  <span>可交付版本</span>
                  <strong>{formatNumber(lifecycleSummary.ready_dataset_version_count)}</strong>
                </div>
                <div>
                  <span>可用导出</span>
                  <strong>{formatNumber(lifecycleSummary.existing_export_count)}</strong>
                </div>
              </div>

              <div className="dashboard-lifecycle-stage-grid">
                {lifecycleStages.map(stage => (
                  <article key={stage.key} className="dashboard-lifecycle-stage-card">
                    <div className="dashboard-lifecycle-stage-heading">
                      <span>{WORKSPACE_LIFECYCLE_STAGE_LABELS[stage.key] || stage.key}</span>
                      <em className={getLifecycleStatusClass(stage.status)}>
                        {WORKSPACE_LIFECYCLE_STATUS_LABELS[stage.status] || stage.status || '未知'}
                      </em>
                    </div>
                    <p>{getStageMetricSummary(stage)}</p>
                    {stage.key === 'data_quality' && (
                      <div className="dashboard-integrity-actions">
                        <div className="dashboard-integrity-progress">
                          <span
                            style={{
                              width: `${Math.max(0, Math.min(100, Number(stage.metrics?.scan_progress_percent || 0)))}%`
                            }}
                          />
                        </div>
                        <div className="dashboard-integrity-meta">
                          <span>
                            {stage.metrics?.snapshot_stale
                              ? '质量快照已过期'
                              : `最近检查：${formatIntegrityTimestamp(stage.metrics?.checked_at)}`}
                          </span>
                          <strong>{formatNumber(stage.metrics?.scan_progress_percent)}%</strong>
                        </div>
                        <button
                          type="button"
                          className="btn-secondary dashboard-integrity-scan-button"
                          onClick={handleStorageIntegrityScan}
                          disabled={
                            storageIntegrityScanning
                            || ['queued', 'running'].includes(stage.metrics?.scan_status)
                          }
                        >
                          <RefreshCw
                            size={14}
                            className={storageIntegrityScanning ? 'is-spinning' : ''}
                            aria-hidden="true"
                          />
                          {stage.metrics?.checked_at ? '重新扫描' : '立即扫描'}
                        </button>
                      </div>
                    )}
                  </article>
                ))}
              </div>

              <div className="dashboard-lifecycle-next-action">
                <span>建议下一步</span>
                <strong>{getLifecycleActionLabel(lifecycleNextAction)}</strong>
                {lifecycleNextAction?.description && <p>{lifecycleNextAction.description}</p>}
                {lifecycleNextAction?.target_tab && (
                  <button
                    type="button"
                    className="btn-secondary dashboard-workflow-action-button"
                    data-target-tab={lifecycleNextAction.target_tab}
                    data-target-section={lifecycleNextAction.target_section || ''}
                    onClick={() => handleWorkflowActionClick(lifecycleNextAction)}
                  >
                    {getWorkflowActionCtaLabel(lifecycleNextAction)}
                  </button>
                )}
              </div>
            </>
          ) : (
            <div className="dashboard-lifecycle-empty">
              生命周期总览暂不可用。大盘保留其他真实指标，不使用伪造的流水线状态。
            </div>
          )}
        </section>

        {trainingPreparation && (
          <section
            className="glass-panel bento-item dashboard-card dashboard-training-prep-panel"
            style={{ gridColumn: 'span 12' }}
            aria-label="通用训练准备摘要"
          >
            <div className="dashboard-lifecycle-header">
              <div className="dashboard-lifecycle-title-block">
                <span className="dashboard-lifecycle-kicker">Training Preparation</span>
                <h3>
                  <Cpu size={17} strokeWidth={2.4} aria-hidden="true" />
                  通用训练准备入口
                </h3>
                <p>统一汇总当前数据是否满足训练准备条件、可导出、可固化为版本，以及下一步应进入哪个训练准备动作。</p>
              </div>
              <span className={getLifecycleStatusClass(trainingPreparation.status)}>
                {WORKSPACE_LIFECYCLE_STATUS_LABELS[trainingPreparation.status] || trainingPreparation.status || '未知'}
              </span>
            </div>

            <div className="dashboard-training-prep-grid">
              <div>
                <span>推荐任务</span>
                <strong>{trainingPreparation?.recommended?.task_type || '暂无'}</strong>
              </div>
              <div>
                <span>推荐导出</span>
                <strong>{trainingPreparation?.recommended?.export_format || '暂无'}</strong>
              </div>
              <div>
                <span>可交付版本</span>
                <strong>{formatNumber(trainingPreparation.dataset_versions?.ready_count)}</strong>
              </div>
              <div>
                <span>当前库可固化</span>
                <strong>{trainingPreparation?.current_dataset_ready ? '是' : '否'}</strong>
              </div>
            </div>

            <div className="dashboard-training-prep-meta">
              <span>
                {trainingPreparation?.snapshot?.cache_hit ? '缓存快照' : '最新计算'} ·
                {' '}
                {formatPreparationTimestamp(trainingPreparation?.snapshot?.generated_at)}
              </span>
              <button
                type="button"
                className="btn-secondary dashboard-training-prep-refresh"
                onClick={handleRefreshTrainingPreparation}
                disabled={trainingPreparationRefreshing}
              >
                <RefreshCw
                  size={14}
                  className={trainingPreparationRefreshing ? 'is-spinning' : ''}
                  aria-hidden="true"
                />
                {trainingPreparationRefreshing ? '刷新中' : '刷新训练准备'}
              </button>
            </div>

            {trainingPrepRefreshReasonLabels.length > 0 && (
              <div className="dashboard-training-prep-refresh-reasons">
                <span>刷新原因</span>
                <div>
                  {trainingPrepRefreshReasonLabels.map(reason => (
                    <em key={reason}>{reason}</em>
                  ))}
                </div>
              </div>
            )}

            <div className="dashboard-training-prep-detail">
              <div>
                <span className="dashboard-training-prep-label">任务预检</span>
                <div className="dashboard-training-prep-chip-row">
                  {trainingPrepTasks.length ? trainingPrepTasks.slice(0, 4).map(task => (
                    <span key={task.task_type} className={`dashboard-training-prep-chip is-${task.ready ? 'ready' : 'blocked'}`}>
                      {task.task_type}: {formatNumber(task.usable_samples)}/{formatNumber(task.minimum_samples)}
                    </span>
                  )) : (
                    <span className="dashboard-training-prep-chip is-muted">暂无任务配置</span>
                  )}
                </div>
              </div>
              <div>
                <span className="dashboard-training-prep-label">导出预检</span>
                <div className="dashboard-training-prep-chip-row">
                  {trainingPrepExports.length ? trainingPrepExports.slice(0, 4).map(item => (
                    <span key={item.format} className={`dashboard-training-prep-chip is-${item.ready ? 'ready' : 'blocked'}`}>
                      {item.format}: {formatNumber(item.usable_images)}
                    </span>
                  )) : (
                    <span className="dashboard-training-prep-chip is-muted">暂无导出配置</span>
                  )}
                </div>
              </div>
            </div>

            {trainingPrepNextAction && (
              <div className="dashboard-lifecycle-next-action dashboard-training-prep-action">
                <span>训练准备下一步</span>
                <strong>{trainingPrepNextAction.label || trainingPrepNextAction.key}</strong>
                {trainingPrepNextAction.description && <p>{trainingPrepNextAction.description}</p>}
                {trainingPrepNextAction?.target_tab && (
                  <button
                    type="button"
                    className="btn-secondary dashboard-workflow-action-button"
                    data-target-tab={trainingPrepNextAction.target_tab}
                    data-target-section={trainingPrepNextAction.target_section || ''}
                    onClick={() => handleWorkflowActionClick(trainingPrepNextAction)}
                  >
                    {getWorkflowActionCtaLabel(trainingPrepNextAction)}
                  </button>
                )}
              </div>
            )}
          </section>
        )}

        <AssetCatalogPanel
          lifecycleSummary={lifecycleSummary}
          onRegistered={loadDashboardData}
          showToast={showToast}
        />

        <div className="glass-panel bento-item dashboard-card flex-column" style={{ gridColumn: 'span 6', padding: '24px', minHeight: '330px' }}>
          <div className="flex-row justify-between align-center" style={{ marginBottom: '22px' }}>
            <h3 style={{ fontSize: '0.9rem', color: 'var(--accent-color)', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <BarChart3 size={17} strokeWidth={2.4} aria-hidden="true" />
              标注类别频率
            </h3>
            <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{classEntries.length} 类</span>
          </div>

          <div className="chart-bar-container flex-column gap-16" style={{ width: '100%' }}>
            {classEntries.length === 0 ? (
              <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', lineHeight: 1.7 }}>
                暂无真实类别频率数据。完成标注或导入数据集后，这里会展示类别分布。
              </div>
            ) : (
              classEntries.map(([className, value]) => {
                const count = Number(value) || 0;
                const percent = Math.round((count / maxClassCount) * 100);

                return (
                  <div key={className} className="chart-bar-item flex-column w-full">
                    <div className="flex-row justify-between" style={{ marginBottom: '6px', fontSize: '12px' }}>
                      <span style={{ color: 'var(--text-secondary)', fontWeight: 600 }}>{className}</span>
                      <span style={{ color: 'var(--accent-color)', fontWeight: 700, fontFamily: 'monospace' }}>{count} 帧</span>
                    </div>
                    <div style={{ height: '8px', background: 'rgba(255,255,255,0.03)', borderRadius: '4px', overflow: 'hidden' }}>
                      <div
                        style={{
                          height: '100%',
                          width: `${percent}%`,
                          background: 'linear-gradient(90deg, var(--accent-color), var(--cyber-green))',
                          borderRadius: 'inherit',
                          transition: 'width 0.7s cubic-bezier(0.16, 1, 0.3, 1)'
                        }}
                      />
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        <div className="glass-panel bento-item dashboard-card flex-column" style={{ gridColumn: 'span 6', padding: '24px', minHeight: '330px' }}>
          <div className="flex-row justify-between align-center" style={{ marginBottom: '22px' }}>
            <h3 style={{ fontSize: '0.9rem', color: 'var(--accent-color)', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <ShieldCheck size={17} strokeWidth={2.4} aria-hidden="true" />
              网关熔断与频控
            </h3>
            <span className={rateLimiterEnabled ? 'badge-ai' : 'badge-lora'} style={{ padding: '3px 8px', borderRadius: '5px', fontSize: '0.7rem' }}>
              {rateLimiterEnabled ? '限流启用' : '限流未启用'}
            </span>
          </div>

          <div className="flex-column gap-16">
            {circuitBreakers.length === 0 ? (
              <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', lineHeight: 1.7 }}>
                暂无熔断器状态。后台状态服务不可用时，大盘会保留离线回显。
              </div>
            ) : (
              circuitBreakers.map(([name, value]) => {
                const isCircuitOpen = value.state === 'OPEN';
                const isConfigured = value.configured !== false;
                return (
                  <div key={name} className="flex-row align-center justify-between" style={{ padding: '12px 14px', border: '1px solid rgba(255,255,255,0.04)', borderRadius: '8px', background: 'rgba(255,255,255,0.01)' }}>
                    <div className="flex-column">
                      <span style={{ fontSize: '0.82rem', fontWeight: 700, color: 'var(--text-primary)', fontFamily: 'monospace' }}>
                        {name.toUpperCase()} API
                      </span>
                      <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                        {isConfigured ? `连续失败计数: ${value.failure_count || 0}` : '尚未配置 API Key'}
                      </span>
                    </div>
                    <span className={isCircuitOpen ? 'badge-lora' : 'badge-ai'} style={{ padding: '4px 10px', borderRadius: '6px', fontSize: '0.72rem', fontWeight: 700 }}>
                      {!isConfigured ? '未启用' : isCircuitOpen ? `已熔断 ${value.cooling_remaining || 0}s` : '正常运行'}
                    </span>
                  </div>
                );
              })
            )}

            <div style={{ marginTop: '4px', borderTop: '1px solid rgba(255,255,255,0.05)', paddingTop: '14px', fontSize: '0.78rem', color: 'var(--text-secondary)' }}>
              <div className="flex-row justify-between" style={{ marginBottom: '8px' }}>
                <span>通用请求限额</span>
                <span style={{ color: 'var(--accent-color)', fontFamily: 'monospace' }}>
                  {systemStatus?.rate_limiter?.requests_per_minute_common || 60} RPM
                </span>
              </div>
              <div className="flex-row justify-between">
                <span>当前状态</span>
                <span style={{ color: rateLimiterEnabled ? 'var(--cyber-green)' : 'var(--text-muted)', fontWeight: 700 }}>
                  {rateLimiterEnabled ? '已启用' : '已禁用'}
                </span>
              </div>
            </div>
          </div>
        </div>

        <div className="glass-panel bento-item dashboard-card w-full flex-column" style={{ gridColumn: 'span 12', padding: '24px', minHeight: '220px' }}>
          <div className="flex-row justify-between align-center" style={{ marginBottom: '20px' }}>
            <h3 style={{ fontSize: '0.9rem', color: 'var(--cyber-green)', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Server size={17} strokeWidth={2.4} aria-hidden="true" />
              Celery Worker 负载
            </h3>
            <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{workers.length} 个节点</span>
          </div>

          {workers.length === 0 ? (
            <div style={{ padding: '26px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.8rem', fontFamily: 'monospace', border: '1px dashed rgba(255,255,255,0.06)', borderRadius: '8px', lineHeight: 1.8 }}>
              <div>暂无活跃 Worker 实例在线。异步视频切片与数据处理算子处于降级等待态。</div>
              <div style={{ marginTop: '8px', color: 'var(--accent-color)', opacity: 0.8 }}>
                提示: 请在项目根目录下执行命令行启动消费节点: <code style={{ background: 'rgba(0,0,0,0.3)', padding: '2px 6px', borderRadius: '4px', border: '1px solid rgba(45,212,191,0.2)', color: 'var(--accent-color)' }}>{workerStartCommand}</code>
              </div>
            </div>
          ) : (
            <div className="workers-hud-grid flex-column gap-12" style={{ width: '100%' }}>
              {workers.map(worker => {
                const isOffline = worker.status === 'offline';
                return (
                  <div key={worker.name} className="worker-hud-card flex-row align-center justify-between" style={{ padding: '15px 18px', border: '1px solid rgba(255,255,255,0.04)', borderRadius: '8px', background: isOffline ? 'rgba(239, 68, 68, 0.03)' : 'rgba(255,255,255,0.01)' }}>
                    <div className="flex-column" style={{ width: '25%', minWidth: 0 }}>
                      <span style={{ fontSize: '0.82rem', fontWeight: 700, color: 'var(--text-primary)', textOverflow: 'ellipsis', overflow: 'hidden', whiteSpace: 'nowrap', fontFamily: 'monospace' }} title={worker.name}>
                        {worker.name}
                      </span>
                      <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>IP: {worker.ip || '--'}</span>
                    </div>

                    <div className="flex-row gap-20 flex-1 justify-center align-center" style={{ fontSize: '0.75rem', fontFamily: 'monospace' }}>
                      {[
                        ['CPU 负载', isOffline ? '--' : `${worker.cpu || 0}%`, '#00f3ff'],
                        ['内存 (RAM)', isOffline ? '--' : `${worker.ram_used || 0} MB`, 'var(--cyber-green)'],
                        ['GPU 负载', isOffline ? '--' : `${worker.gpu || 0}%`, 'var(--cyber-gold)'],
                        ['FPS (帧率)', isOffline ? '--' : worker.fps || 0, '#ef4444']
                      ].map(([label, value, color]) => (
                        <div key={label} className="flex-column align-center" style={{ width: '80px' }}>
                          <span style={{ color: 'var(--text-muted)', fontSize: '0.65rem' }}>{label}</span>
                          <span style={{ color: isOffline ? 'var(--text-muted)' : color, fontWeight: 700 }}>{value}</span>
                        </div>
                      ))}
                    </div>

                    <span className={isOffline ? 'badge-lora' : 'badge-ai'} style={{ minWidth: '96px', textAlign: 'center', padding: '4px 10px', borderRadius: '6px', fontSize: '0.72rem', fontWeight: 700 }}>
                      {isOffline ? '离线' : '在线'}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="glass-panel bento-item dashboard-card flex-row align-center justify-between" style={{ gridColumn: 'span 12', padding: '18px 22px' }}>
          <div className="flex-row align-center gap-12">
            <Clock3 size={17} color="var(--accent-color)" strokeWidth={2.3} aria-hidden="true" />
            <span style={{ color: 'var(--text-secondary)', fontSize: '0.8rem' }}>
              大盘每 10 秒自动刷新一次，后端不可用时保持离线回显。
            </span>
          </div>
          {!systemStatus && (
            <span className="badge-lora" style={{ padding: '4px 10px', borderRadius: '6px', fontSize: '0.72rem', display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
              <AlertTriangle size={13} strokeWidth={2.4} aria-hidden="true" />
              后台状态不可用
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
