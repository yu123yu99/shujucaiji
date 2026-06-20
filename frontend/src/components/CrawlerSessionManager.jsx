import { useEffect, useMemo, useRef, useState } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileUp,
  LogIn,
  Power,
  RefreshCw,
  Save,
  Trash2
} from 'lucide-react';
import { apiService } from '../services/api';

const TERMINAL_STATUSES = new Set(['completed', 'failed', 'cancelled', 'timed_out']);

function parseDomains(value) {
  return value
    .split(/[\s,，]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export default function CrawlerSessionManager({
  profiles = [],
  selectedProfile = '',
  setSelectedProfile = () => {},
  onRefresh = async () => {},
  targetUrl = '',
  disabled = false,
  showToast = () => {},
  showConfirm
}) {
  const fileInputRef = useRef(null);
  const [expanded, setExpanded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [profileId, setProfileId] = useState('');
  const [label, setLabel] = useState('');
  const [domains, setDomains] = useState('');
  const [loginUrl, setLoginUrl] = useState('');
  const [operation, setOperation] = useState(null);

  const selectedMetadata = useMemo(
    () => profiles.find((profile) => profile.id === selectedProfile) || null,
    [profiles, selectedProfile]
  );

  useEffect(() => {
    if (!operation?.operation_id || TERMINAL_STATUSES.has(operation.status)) {
      return undefined;
    }
    const interval = window.setInterval(async () => {
      try {
        const next = await apiService.getInteractiveCrawlerSession(operation.operation_id);
        setOperation(next);
        if (next.status === 'completed') {
          await onRefresh();
          setSelectedProfile(next.profile_id);
          showToast('登录会话已加密保存到数据库', 'success');
        } else if (TERMINAL_STATUSES.has(next.status) && next.status !== 'completed') {
          showToast(next.message || '登录会话未完成', 'error');
        }
      } catch (error) {
        window.clearInterval(interval);
        showToast(`读取登录状态失败: ${error.message}`, 'error');
      }
    }, 800);
    return () => window.clearInterval(interval);
  }, [operation?.operation_id, operation?.status, onRefresh, setSelectedProfile, showToast]);

  const formPayload = () => ({
    profile_id: profileId.trim(),
    label: label.trim() || profileId.trim(),
    allowed_domains: parseDomains(domains)
  });

  const validateMetadata = () => {
    const payload = formPayload();
    if (!payload.profile_id || payload.allowed_domains.length === 0) {
      showToast('请填写会话 ID 和至少一个允许域名', 'warning');
      return null;
    }
    return payload;
  };

  const handleImportFile = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    const metadata = validateMetadata();
    if (!metadata) return;
    setBusy(true);
    try {
      const parsed = JSON.parse(await file.text());
      const storage_state = parsed.storage_state || parsed;
      const saved = await apiService.importCrawlerSession({
        ...metadata,
        storage_state
      });
      await onRefresh();
      setSelectedProfile(saved.id);
      showToast('会话文件已加密导入数据库', 'success');
    } catch (error) {
      showToast(`导入会话失败: ${error.message}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleStartInteractive = async () => {
    const metadata = validateMetadata();
    if (!metadata || !loginUrl.trim()) {
      if (metadata) showToast('请填写网站登录地址', 'warning');
      return;
    }
    setBusy(true);
    try {
      const next = await apiService.startInteractiveCrawlerSession({
        ...metadata,
        login_url: loginUrl.trim()
      });
      setOperation(next);
      showToast('登录浏览器正在启动', 'info');
    } catch (error) {
      showToast(`启动登录浏览器失败: ${error.message}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleCapture = async () => {
    if (!operation?.operation_id) return;
    setBusy(true);
    try {
      setOperation(await apiService.captureInteractiveCrawlerSession(operation.operation_id));
    } catch (error) {
      showToast(`保存会话失败: ${error.message}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleCancel = async () => {
    if (!operation?.operation_id) return;
    setBusy(true);
    try {
      setOperation(await apiService.cancelInteractiveCrawlerSession(operation.operation_id));
    } catch (error) {
      showToast(`取消登录失败: ${error.message}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleVerify = async () => {
    if (!selectedProfile || !targetUrl) {
      showToast('请选择会话并填写目标网址', 'warning');
      return;
    }
    setBusy(true);
    try {
      const result = await apiService.verifyCrawlerSession(selectedProfile, targetUrl);
      await onRefresh();
      showToast(result.valid ? '会话验证通过' : '会话验证失败', result.valid ? 'success' : 'error');
    } catch (error) {
      showToast(`验证会话失败: ${error.message}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleToggle = async () => {
    if (!selectedMetadata) return;
    setBusy(true);
    try {
      await apiService.updateCrawlerSession(selectedMetadata.id, !selectedMetadata.enabled);
      await onRefresh();
      showToast(selectedMetadata.enabled ? '会话已禁用' : '会话已启用', 'success');
    } catch (error) {
      showToast(`更新会话失败: ${error.message}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const deleteSelected = async () => {
    if (!selectedMetadata) return;
    setBusy(true);
    try {
      await apiService.deleteCrawlerSession(selectedMetadata.id);
      setSelectedProfile('');
      await onRefresh();
      showToast('会话已删除', 'success');
    } catch (error) {
      showToast(`删除会话失败: ${error.message}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = () => {
    if (!selectedMetadata) return;
    if (showConfirm) {
      showConfirm(
        '删除登录会话',
        `确定删除“${selectedMetadata.label || selectedMetadata.id}”吗？已采集的数据不会被删除。`,
        deleteSelected
      );
      return;
    }
    deleteSelected();
  };

  return (
    <section className="crawler-session-panel">
      <div className="crawler-session-header">
        <div>
          <span className="crawler-advanced-kicker">授权访问</span>
          <strong>数据库登录会话</strong>
        </div>
        <button
          type="button"
          className="crawler-session-expand"
          onClick={() => setExpanded((value) => !value)}
          disabled={disabled}
          title={expanded ? '收起会话管理' : '展开会话管理'}
        >
          {expanded ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
        </button>
      </div>

      <select
        value={selectedProfile}
        onChange={(event) => setSelectedProfile(event.target.value)}
        className="input-field crawler-select-field"
        disabled={disabled || busy}
      >
        <option value="">不使用数据库会话</option>
        {profiles.map((profile) => (
          <option key={profile.id} value={profile.id} disabled={!profile.enabled}>
            {profile.label || profile.id}{profile.enabled ? '' : '（已禁用）'}
          </option>
        ))}
      </select>

      {selectedMetadata && (
        <div className="crawler-session-summary">
          <span>{selectedMetadata.allowed_domains?.join('、')}</span>
          <span className={`crawler-session-status is-${selectedMetadata.last_verification_status || 'not_verified'}`}>
            {selectedMetadata.last_verification_status === 'valid' ? '已验证' : '未验证'}
          </span>
        </div>
      )}

      {expanded && (
        <div className="crawler-session-controls">
          <div className="crawler-session-fields">
            <input
              className="input-field"
              value={profileId}
              onChange={(event) => setProfileId(event.target.value)}
              placeholder="会话 ID，例如 member_gallery"
              disabled={busy}
            />
            <input
              className="input-field"
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              placeholder="显示名称"
              disabled={busy}
            />
            <input
              className="input-field"
              value={domains}
              onChange={(event) => setDomains(event.target.value)}
              placeholder="允许域名，多个用逗号分隔"
              disabled={busy}
            />
            <input
              className="input-field"
              type="url"
              value={loginUrl}
              onChange={(event) => setLoginUrl(event.target.value)}
              placeholder="https://example.com/login"
              disabled={busy}
            />
          </div>

          <div className="crawler-session-actions">
            <button type="button" className="btn-secondary" onClick={handleStartInteractive} disabled={busy}>
              <LogIn size={14} /> 打开登录浏览器
            </button>
            <button type="button" className="btn-secondary" onClick={() => fileInputRef.current?.click()} disabled={busy}>
              <FileUp size={14} /> 导入会话文件
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept="application/json,.json"
              hidden
              onChange={handleImportFile}
            />
          </div>

          {operation && (
            <div className={`crawler-session-operation is-${operation.status}`}>
              <span>{operation.message}</span>
              {operation.status === 'waiting_for_login' && (
                <div className="crawler-session-actions">
                  <button type="button" className="btn-premium-action" onClick={handleCapture} disabled={busy}>
                    <Save size={14} /> 保存当前会话
                  </button>
                  <button type="button" className="btn-secondary" onClick={handleCancel} disabled={busy}>
                    取消
                  </button>
                </div>
              )}
            </div>
          )}

          {selectedMetadata && (
            <div className="crawler-session-actions crawler-session-maintenance">
              <button type="button" className="btn-secondary" onClick={handleVerify} disabled={busy || !targetUrl}>
                {busy ? <RefreshCw size={14} /> : <CheckCircle2 size={14} />} 验证
              </button>
              <button type="button" className="btn-secondary" onClick={handleToggle} disabled={busy}>
                <Power size={14} /> {selectedMetadata.enabled ? '禁用' : '启用'}
              </button>
              <button type="button" className="btn-secondary is-danger" onClick={handleDelete} disabled={busy}>
                <Trash2 size={14} /> 删除
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
