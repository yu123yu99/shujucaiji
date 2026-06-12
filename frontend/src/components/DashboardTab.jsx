import { useState, useEffect, useRef, useCallback } from 'react';
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Clock3,
  Database,
  Image as ImageIcon,
  Server,
  ShieldCheck,
  Video,
  Cpu
} from 'lucide-react';
import { apiService } from '../services/api';

const EMPTY_STATS = {
  totalImages: 0,
  labeledImages: 0,
  unlabeledImages: 0,
  processingImages: 0,
  videoTasks: 0,
  modelsCount: 0,
  classDistribution: {}
};

function safeArray(value) {
  return Array.isArray(value) ? value : [];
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

export default function DashboardTab({ showToast }) {
  const [loading, setLoading] = useState(true);
  const [stats, setStats] = useState(EMPTY_STATS);
  const [workers, setWorkers] = useState([]);
  const [systemStatus, setSystemStatus] = useState(null);
  const containerRef = useRef(null);

  const loadDashboardData = useCallback(async () => {
    setLoading(true);

    const [
      imagesResult,
      videoTasksResult,
      modelsResult,
      classDistributionResult,
      workersResult,
      systemStatusResult
    ] = await Promise.allSettled([
      apiService.getImages(),
      apiService.getVideoTasks(),
      apiService.getModels(),
      apiService.getDatasetClassDistribution('detection'),
      apiService.getCeleryWorkers(),
      apiService.getSystemStatus()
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
    setLoading(false);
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

  if (loading && stats.totalImages === 0) {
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
            subtitle="反馈微调资产"
            Icon={Cpu}
            tone="var(--cyber-gold)"
          />
        </div>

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
              <div>暂无活跃 Worker 实例在线。异步模型微调与视频切片算子处于降级等待态。</div>
              <div style={{ marginTop: '8px', color: 'var(--accent-color)', opacity: 0.8 }}>
                提示: 请在项目根目录下执行命令行启动消费节点: <code style={{ background: 'rgba(0,0,0,0.3)', padding: '2px 6px', borderRadius: '4px', border: '1px solid rgba(45,212,191,0.2)', color: 'var(--accent-color)' }}>celery -A src.runtime.worker worker --loglevel=info</code>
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
