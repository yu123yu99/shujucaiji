import { useCallback, useEffect, useState } from 'react';
import { Database, Loader2, RefreshCw, RotateCcw, ShieldCheck } from 'lucide-react';

import { apiService } from '../../services/api';
import './DatabaseRecoveryPanel.css';


const formatBytes = value => {
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

export default function DatabaseRecoveryPanel({ showToast }) {
  const [backups, setBackups] = useState([]);
  const [selectedFilename, setSelectedFilename] = useState('');
  const [verification, setVerification] = useState(null);
  const [preflight, setPreflight] = useState(null);
  const [loading, setLoading] = useState(true);
  const [action, setAction] = useState('');
  const [error, setError] = useState('');

  const loadBackups = useCallback(async () => {
    setLoading(true);
    try {
      const result = await apiService.getDatabaseBackups();
      const items = result.items || [];
      setBackups(items);
      setSelectedFilename(previous => (
        items.some(item => item.filename === previous)
          ? previous
          : items[0]?.filename || ''
      ));
      setError('');
    } catch (requestError) {
      setError(requestError.message || '数据库备份列表读取失败。');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadBackups();
  }, [loadBackups]);

  const createBackup = async () => {
    setAction('create');
    try {
      const created = await apiService.createDatabaseBackup();
      setSelectedFilename(created.filename);
      setVerification(created);
      setPreflight(null);
      await loadBackups();
      showToast?.('PostgreSQL 备份已创建并通过校验', 'success');
    } catch (requestError) {
      const message = requestError.message || '数据库备份创建失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setAction('');
    }
  };

  const verifySelected = async () => {
    if (!selectedFilename) return;
    setAction('verify');
    try {
      const result = await apiService.verifyDatabaseBackup(selectedFilename);
      setVerification(result);
      setPreflight(null);
      setError(result.verified ? '' : '备份校验失败，禁止用于恢复。');
      showToast?.(
        result.verified ? '备份完整性校验通过' : '备份完整性校验失败',
        result.verified ? 'success' : 'error'
      );
    } catch (requestError) {
      setError(requestError.message || '数据库备份校验失败。');
    } finally {
      setAction('');
    }
  };

  const preflightRestore = async () => {
    if (!selectedFilename) return;
    setAction('preflight');
    try {
      const result = await apiService.getDatabaseRestorePreflight(selectedFilename);
      setPreflight(result);
      setVerification(result.verification || null);
      setError('');
      showToast?.('离线恢复预检已生成', 'success');
    } catch (requestError) {
      const message = requestError.message || '数据库恢复预检失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setAction('');
    }
  };

  return (
    <section className="health-hud-card database-recovery-panel" aria-label="数据库备份与恢复">
      <header className="database-recovery-header">
        <div>
          <span>可恢复运行</span>
          <h4><Database size={15} aria-hidden="true" /> PostgreSQL 备份与恢复</h4>
        </div>
        <div className="database-recovery-actions">
          <button type="button" onClick={loadBackups} disabled={loading || Boolean(action)}>
            <RefreshCw size={13} className={loading ? 'spin' : ''} />
            刷新
          </button>
          <button type="button" className="is-primary" onClick={createBackup} disabled={Boolean(action)}>
            {action === 'create' ? <Loader2 size={13} className="spin" /> : <Database size={13} />}
            创建备份
          </button>
        </div>
      </header>

      <div className="database-recovery-body">
        <div className="database-recovery-list" aria-busy={loading}>
          {backups.length === 0 ? (
            <span className="database-recovery-empty">
              {loading ? '正在读取备份目录…' : '尚未创建数据库备份。'}
            </span>
          ) : backups.slice(0, 6).map(backup => (
            <button
              type="button"
              className={backup.filename === selectedFilename ? 'is-selected' : ''}
              key={backup.filename}
              onClick={() => {
                setSelectedFilename(backup.filename);
                setVerification(null);
                setPreflight(null);
              }}
            >
              <span>{backup.filename}</span>
              <small>{formatBytes(backup.size_bytes)} · {backup.checksum_valid ? '校验值匹配' : '待校验'}</small>
            </button>
          ))}
        </div>

        <div className="database-recovery-detail">
          <div className="database-recovery-detail-head">
            <span>{selectedFilename || '未选择备份'}</span>
            {verification && (
              <strong className={verification.verified ? 'is-ready' : 'is-invalid'}>
                <ShieldCheck size={13} />
                {verification.verified ? '可恢复' : '不可恢复'}
              </strong>
            )}
          </div>
          <div className="database-recovery-detail-actions">
            <button type="button" onClick={verifySelected} disabled={!selectedFilename || Boolean(action)}>
              {action === 'verify' ? <Loader2 size={13} className="spin" /> : <ShieldCheck size={13} />}
              校验备份
            </button>
            <button type="button" onClick={preflightRestore} disabled={!selectedFilename || Boolean(action)}>
              {action === 'preflight' ? <Loader2 size={13} className="spin" /> : <RotateCcw size={13} />}
              生成恢复预检
            </button>
          </div>
          {preflight && (
            <div className="database-recovery-preflight">
              <strong>恢复必须在平台停止后离线执行</strong>
              <span>
                目标数据库：{preflight.target_database} · 环境变量：
                {(preflight.environment_requirements || []).join(', ')}
              </span>
              <code>{(preflight.command || []).join(' ')}</code>
              {preflight.requires_platform_shutdown ? (
                <small>运行中的服务不会直接覆盖当前数据库。</small>
              ) : null}
            </div>
          )}
          {error && <span className="database-recovery-error" role="alert">{error}</span>}
        </div>
      </div>
    </section>
  );
}

