import { useState, useEffect } from 'react';
import './SystemHealthPanel.css';

import { apiService } from '../services/api';
import DatabaseRecoveryPanel from './system/DatabaseRecoveryPanel';

/**
 * 赛博朋克风格的大模型API熔断器、限流器及分布式 Worker 节点大盘 HUD 监控组件
 * 贯彻 SOLID 职责单一与高度模块化原则
 */
export default function SystemHealthPanel({ showToast }) {
  const [statusData, setStatusData] = useState(null);
  const [workers, setWorkers] = useState([]);
  const [cleanupLoading, setCleanupLoading] = useState(false);

  useEffect(() => {
    let disposed = false;
    const refreshHealth = async () => {
      try {
        const [status, workersList] = await Promise.all([
          apiService.getSystemStatus(),
          apiService.getCeleryWorkers()
        ]);
        if (!disposed) {
          setStatusData(status);
          setWorkers(workersList || []);
        }
      } catch (err) {
        console.error("加载底座健康状态失败:", err);
      }
    };
    refreshHealth();
    const interval = window.setInterval(refreshHealth, 4000);

    return () => {
      disposed = true;
      window.clearInterval(interval);
    };
  }, []);

  const handleCleanupOffline = async () => {
    setCleanupLoading(true);
    try {
      const res = await apiService.cleanupOfflineWorkers();
      if (res.status === 'success') {
        showToast(res.message, "success");
        const wList = await apiService.getCeleryWorkers();
        setWorkers(wList);
      }
    } catch (err) {
      showToast(`物理清除失败: ${err.message}`, "error");
    } finally {
      setCleanupLoading(false);
    }
  };

  if (!statusData) {
    return (
      <div className="glass-panel" style={{ padding: '15px', color: 'rgba(255,255,255,0.4)', fontSize: '0.8rem', fontFamily: 'monospace' }}>
        正在加载控制网关遥测...
      </div>
    );
  }

  const { rate_limiter, circuit_breakers } = statusData;
  const runtimePreflight = statusData.runtime_environment || {};
  const runtimeStatusLabel = {
    ready: '就绪',
    warning: '需确认',
    blocked: '阻塞'
  }[runtimePreflight.status] || '未检测';
  const secretExposureBlocked = runtimePreflight.database?.connection_secret_exposed === false;
  const recoveryToolsReady = Boolean(
    runtimePreflight.postgresql?.psql_exists
    && runtimePreflight.postgresql?.pg_dump_exists
    && runtimePreflight.postgresql?.pg_restore_exists
  );

  return (
    <div className="system-health-panel-container">

      {/* 1. API 熔断状态网关 (Circuit Breaker HUD) - 占 5/12 列 */}
      <div className="health-hud-card health-hud-card-circuit">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px', borderBottom: '1px solid var(--border-color)', paddingBottom: '6px' }}>
          <h4 style={{ margin: 0, fontSize: '0.85rem', color: 'var(--accent-color)', fontFamily: 'var(--font-sans)', letterSpacing: '0.02em' }}>
            API 熔断保护网关
          </h4>
          <span className="system-pulse-dot" style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--accent-color)' }} />
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          {Object.entries(circuit_breakers).map(([name, cb]) => {
            let stateColor = 'var(--cyber-green)'; // CLOSED -> Green
            let stateText = '正常 (CLOSED)';
            let bgShadow = 'var(--accent-glow)';
            let isAlert = false;

            if (!cb.configured) {
              stateColor = 'var(--text-muted)';
              stateText = '禁用 / 未配置';
              bgShadow = 'transparent';
            } else if (cb.state === 'OPEN') {
              stateColor = 'var(--danger)'; // OPEN -> Red
              stateText = '熔断 / 阻断';
              bgShadow = 'rgba(239, 68, 68, 0.08)';
              isAlert = true;
            } else if (cb.state === 'HALF_OPEN') {
              stateColor = 'var(--warning)'; // HALF_OPEN -> Yellow
              stateText = '半开 / 侦测恢复';
              bgShadow = 'rgba(245, 158, 11, 0.06)';
            }

            return (
              <div
                key={name}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '8px 12px',
                  borderRadius: '6px',
                  background: 'rgba(255,255,255,0.01)',
                  border: `1px solid ${isAlert ? 'rgba(239, 68, 68, 0.25)' : 'var(--border-color)'}`,
                  boxShadow: `inset 0 0 10px ${bgShadow}`
                }}
              >
                <div>
                  <span style={{ fontSize: '0.8rem', fontWeight: 'bold', color: 'var(--text-primary)', textTransform: 'uppercase', fontFamily: 'monospace' }}>
                    {name.toUpperCase()} 接口
                  </span>
                  {cb.state === 'OPEN' && (
                    <div style={{ fontSize: '0.7rem', color: 'var(--danger)', marginTop: '2px', fontFamily: 'monospace' }}>
                      冷却重连探针: {cb.cooling_remaining}s
                    </div>
                  )}
                </div>

                <div style={{ textAlign: 'right' }}>
                  <span style={{
                    fontSize: '0.75rem',
                    fontWeight: 'bold',
                    color: stateColor,
                    fontFamily: 'monospace'
                  }}>
                    ● {stateText}
                  </span>
                  {cb.configured ? (
                    <div style={{ fontSize: '0.65rem', color: 'var(--text-muted)', marginTop: '1px' }}>
                      连续失败频次: {cb.failure_count} 次
                    </div>
                  ) : (
                    <div style={{ fontSize: '0.65rem', color: 'var(--text-muted)', marginTop: '1px' }}>
                      配置 API Key 后启用
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* 2. RateLimiter 分布式高精频控大盘 (Rate Limiter Quota) - 占 7/12 列 */}
      <div className="health-hud-card health-hud-card-limiter">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px', borderBottom: '1px solid var(--border-color)', paddingBottom: '6px' }}>
          <h4 style={{ margin: 0, fontSize: '0.85rem', color: 'var(--accent-color)', fontFamily: 'var(--font-sans)', letterSpacing: '0.02em' }}>
            API 请求频控限额
          </h4>
          <span style={{ fontSize: '0.7rem', color: rate_limiter.enabled ? 'var(--cyber-green)' : 'var(--text-muted)', fontWeight: 'bold' }}>
            {rate_limiter.enabled ? "已启用" : "已禁用"}
          </span>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', marginTop: '15px' }}>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.75rem', color: 'var(--text-secondary)', marginBottom: '4px' }}>
              <span>普通低开销请求限制 (Common Routes)</span>
              <span style={{ fontFamily: 'monospace', color: 'var(--accent-color)', fontWeight: 'bold' }}>{rate_limiter.requests_per_minute_common} 次/分钟</span>
            </div>
            <div style={{ width: '100%', height: '4px', background: 'var(--border-color)', borderRadius: '2px', overflow: 'hidden' }}>
              <div style={{ width: '45%', height: '100%', background: 'var(--accent-color)' }} />
            </div>
          </div>

          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.75rem', color: 'var(--text-secondary)', marginBottom: '4px' }}>
              <span>重度深度学习算力请求 (Heavy Compute)</span>
              <span style={{ fontFamily: 'monospace', color: 'var(--danger)', fontWeight: 'bold' }}>{rate_limiter.requests_per_minute_heavy} 次/分钟</span>
            </div>
            <div style={{ width: '100%', height: '4px', background: 'var(--border-color)', borderRadius: '2px', overflow: 'hidden' }}>
              <div style={{ width: '20%', height: '100%', background: 'var(--danger)' }} />
            </div>
          </div>

          <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', background: 'var(--shimmer-bg)', padding: '6px 8px', borderRadius: '4px', border: '1px solid var(--border-color)', textAlign: 'center', marginTop: '5px' }}>
            ℹ️ VIP Level 3 API-Key 会自动在底层触发 {rate_limiter.requests_per_minute_common * 3} 次/分钟 自适应加倍限额
          </div>
        </div>
      </div>

      <div className={`health-hud-card runtime-preflight-card is-${runtimePreflight.status || 'unknown'}`}>
        <div className="runtime-preflight-header">
          <div>
            <span>平台运行环境预检</span>
            <h4>Python / PostgreSQL / 数据库配置</h4>
          </div>
          <strong>{runtimeStatusLabel}</strong>
        </div>
        <div className="runtime-preflight-grid">
          <div>
            <span>Python</span>
            <strong>{runtimePreflight.python?.configured_exists ? '路径可用' : '路径缺失'}</strong>
            <small title={runtimePreflight.python?.configured_path || ''}>
              {runtimePreflight.python?.matches_current ? '当前解释器匹配' : '解释器需确认'}
            </small>
          </div>
          <div>
            <span>PostgreSQL</span>
            <strong>{recoveryToolsReady ? '客户端与恢复工具可用' : '客户端工具不完整'}</strong>
            <small title={runtimePreflight.postgresql?.psql_path || ''}>
              {runtimePreflight.postgresql?.install_dir_exists ? '安装目录存在' : '安装目录缺失'}
            </small>
          </div>
          <div>
            <span>数据库</span>
            <strong>
              {runtimePreflight.database?.configured_type || '未配置'}
              {' / '}
              {runtimePreflight.database?.expected_type || '未指定'}
            </strong>
            <small>
              密码{runtimePreflight.database?.password_configured ? '已配置' : '未配置'}
              {secretExposureBlocked ? ' · 未回显密钥' : ''}
            </small>
          </div>
        </div>
        {(runtimePreflight.blockers?.length > 0 || runtimePreflight.warnings?.length > 0) && (
          <div className="runtime-preflight-messages">
            {runtimePreflight.blockers?.map((message) => (
              <span className="is-blocker" key={`blocker-${message}`}>{message}</span>
            ))}
            {runtimePreflight.warnings?.map((message) => (
              <span className="is-warning" key={`warning-${message}`}>{message}</span>
            ))}
          </div>
        )}
      </div>

      {/* 3. Celery 分布式 Worker 节点大盘 (Distributed Workers HUD) - 占 12/12 列 */}
      <DatabaseRecoveryPanel showToast={showToast} />

      <div className="health-hud-card health-hud-card-workers">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px', borderBottom: '1px solid var(--border-color)', paddingBottom: '6px' }}>
          <h4 style={{ margin: 0, fontSize: '0.85rem', color: 'var(--cyber-green)', fontFamily: 'var(--font-sans)', letterSpacing: '0.02em' }}>
            AI 计算节点监控
          </h4>
          {workers.some(w => w.status === 'offline') && (
            <button
              onClick={handleCleanupOffline}
              disabled={cleanupLoading}
              style={{
                background: 'rgba(239, 68, 68, 0.15)',
                border: '1px solid rgba(239, 68, 68, 0.3)',
                borderRadius: '4px',
                color: 'var(--danger)',
                fontSize: '9px',
                padding: '2px 6px',
                cursor: 'pointer',
                fontFamily: 'monospace'
              }}
            >
              {cleanupLoading ? "正在清理..." : "清理离线节点"}
            </button>
          )}
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', maxHeight: '200px', overflowY: 'auto', paddingRight: '4px' }} className="custom-scrollbar">
          {workers.length === 0 ? (
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', padding: '15px 0', textAlign: 'center' }}>
              ⚠️ 当前未检出任何活动状态的 Celery 分布式 Worker。系统将自适应降级为本地轻量级 BackgroundTasks 运行。
            </div>
          ) : (
            workers.map((w) => {
              const isOnline = w.status === 'online';
              return (
                <div
                  key={w.name}
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    padding: '8px 10px',
                    borderRadius: '6px',
                    background: 'rgba(255,255,255,0.01)',
                    border: '1px solid var(--border-color)',
                    gap: '6px'
                  }}
                >
                  {/* 首行状态 */}
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      <span
                        style={{
                          width: '6px',
                          height: '6px',
                          borderRadius: '50%',
                          background: isOnline ? 'var(--cyber-green)' : 'var(--danger)',
                          boxShadow: isOnline ? '0 0 6px var(--cyber-green)' : 'none'
                        }}
                      />
                      <span style={{ fontSize: '0.75rem', fontWeight: 'bold', color: 'var(--text-primary)', fontFamily: 'monospace' }} title={w.name}>
                        {w.name.substring(0, 14)}
                      </span>
                    </div>
                    <span style={{ fontSize: '0.65rem', color: 'var(--text-muted)', fontFamily: 'monospace' }}>
                      IP: {w.ip} | FPS: <span style={{ color: 'var(--cyber-green)', fontWeight: 'bold' }}>{isOnline ? w.fps || 0 : 0}</span>
                    </span>
                  </div>

                  {/* 详细资源遥测 (若在线则显示) */}
                  {isOnline && (
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px', fontSize: '0.65rem', color: 'var(--text-secondary)', fontFamily: 'monospace' }}>
                      {/* CPU 负载 */}
                      <div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '2px' }}>
                          <span>CPU 负载:</span>
                          <span style={{ color: 'var(--accent-color)' }}>{w.cpu}%</span>
                        </div>
                        <div style={{ width: '100%', height: '3px', background: 'var(--border-color)', borderRadius: '1.5px', overflow: 'hidden' }}>
                          <div style={{ width: `${w.cpu}%`, height: '100%', background: 'var(--accent-color)' }} />
                        </div>
                      </div>
                      {/* GPU 负载 */}
                      <div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '2px' }}>
                          <span>GPU 负载:</span>
                          <span style={{ color: 'var(--cyber-green)' }}>{w.gpu}%</span>
                        </div>
                        <div style={{ width: '100%', height: '3px', background: 'var(--border-color)', borderRadius: '1.5px', overflow: 'hidden' }}>
                          <div style={{ width: `${w.gpu}%`, height: '100%', background: 'var(--cyber-green)' }} />
                        </div>
                      </div>
                      {/* 物理内存 (RAM) */}
                      <div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '2px' }}>
                          <span>内存 (RAM):</span>
                          <span>{w.ram_used}M/{w.ram_total}M</span>
                        </div>
                        <div style={{ width: '100%', height: '3px', background: 'var(--border-color)', borderRadius: '1.5px', overflow: 'hidden' }}>
                          <div style={{ width: `${Math.min(100, (w.ram_used / w.ram_total) * 100)}%`, height: '100%', background: 'var(--text-muted)' }} />
                        </div>
                      </div>
                      {/* 显存占用 (VRAM) */}
                      <div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '2px' }}>
                          <span>显存 (VRAM):</span>
                          <span style={{ color: 'var(--warning)' }}>{w.vram_used}M/{w.vram_total}M</span>
                        </div>
                        <div style={{ width: '100%', height: '3px', background: 'var(--border-color)', borderRadius: '1.5px', overflow: 'hidden' }}>
                          <div style={{ width: `${Math.min(100, (w.vram_used / w.vram_total) * 100)}%`, height: '100%', background: 'var(--warning)' }} />
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>

    </div>
  );
}
