import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  Link2,
  Loader2,
  Plus,
  UploadCloud
} from 'lucide-react';

import { apiService } from '../services/api';
import GenericAssetWorkbench from './GenericAssetWorkbench';


const EMPTY_FORM = {
  name: '',
  uri: '',
  modality: '',
  source_type: ''
};

const EMPTY_WORKSPACE_FORM = {
  name: '',
  description: ''
};


export default function AssetCatalogPanel({
  lifecycleSummary = null,
  onRegistered = () => {},
  showToast
}) {
  const [capabilities, setCapabilities] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [loadingCapabilities, setLoadingCapabilities] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [lastRegistered, setLastRegistered] = useState(null);
  const [workspaces, setWorkspaces] = useState([]);
  const [selectedWorkspaceId, setSelectedWorkspaceId] = useState('');
  const [workspaceForm, setWorkspaceForm] = useState(EMPTY_WORKSPACE_FORM);
  const [workspaceSubmitting, setWorkspaceSubmitting] = useState(false);
  const [localUploadFile, setLocalUploadFile] = useState(null);
  const [localUploadModality, setLocalUploadModality] = useState('');
  const [localUploadProgress, setLocalUploadProgress] = useState(0);
  const [localUploadSubmitting, setLocalUploadSubmitting] = useState(false);
  const localUploadInputRef = useRef(null);

  useEffect(() => {
    let active = true;

    async function loadCapabilities() {
      setLoadingCapabilities(true);
      try {
        const response = await apiService.getAssetCapabilities();
        if (!active) return;
        setCapabilities(response);
        setForm(previous => ({
          ...previous,
          modality: previous.modality || response.supported_modalities?.[0] || '',
          source_type: previous.source_type || response.default_source_type || ''
        }));
        const uploadExtensions = response.upload?.allowed_extensions_by_modality || {};
        const uploadModalities = response.supported_modalities?.filter(
          modality => Array.isArray(uploadExtensions[modality])
            && uploadExtensions[modality].length > 0
        ) || [];
        setLocalUploadModality(previous => (
          uploadModalities.includes(previous)
            ? previous
            : uploadModalities[0] || ''
        ));
        setError('');
      } catch (requestError) {
        if (!active) return;
        setError(requestError.message || '资产能力配置暂不可用。');
      } finally {
        if (active) setLoadingCapabilities(false);
      }
    }

    loadCapabilities();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;

    async function loadWorkspaces() {
      try {
        const response = await apiService.getAssetWorkspaces();
        if (!active) return;
        const items = response.items || [];
        setWorkspaces(items);
        setSelectedWorkspaceId(previous => (
          items.some(workspace => workspace.workspace_id === previous)
            ? previous
            : items[0]?.workspace_id || ''
        ));
      } catch (requestError) {
        if (!active) return;
        setError(requestError.message || '数据工作空间读取失败。');
      }
    }

    loadWorkspaces();
    return () => {
      active = false;
    };
  }, []);

  const modalityDistribution = lifecycleSummary?.modality_distribution || {};
  const modalityEntries = Object.entries(modalityDistribution);
  const supportedModalities = capabilities?.supported_modalities || [];
  const supportedSourceTypes = capabilities?.supported_source_types || [];
  const uploadExtensionsByModality = (
    capabilities?.upload?.allowed_extensions_by_modality || {}
  );
  const uploadModalities = supportedModalities.filter(
    modality => Array.isArray(uploadExtensionsByModality[modality])
      && uploadExtensionsByModality[modality].length > 0
  );
  const selectedUploadExtensions = (
    uploadExtensionsByModality[localUploadModality] || []
  );
  const localUploadAccept = selectedUploadExtensions.join(',');

  const updateField = event => {
    const { name, value } = event.target;
    setForm(previous => ({ ...previous, [name]: value }));
  };

  const updateWorkspaceField = event => {
    const { name, value } = event.target;
    setWorkspaceForm(previous => ({ ...previous, [name]: value }));
  };

  const handleWorkspaceSubmit = async event => {
    event.preventDefault();
    if (!workspaceForm.name.trim()) {
      setError('请填写工作空间名称。');
      return;
    }
    setWorkspaceSubmitting(true);
    setError('');
    try {
      const workspace = await apiService.createAssetWorkspace({
        name: workspaceForm.name.trim(),
        description: workspaceForm.description.trim(),
        metadata: {}
      });
      setWorkspaces(previous => [workspace, ...previous]);
      setSelectedWorkspaceId(workspace.workspace_id);
      setWorkspaceForm(EMPTY_WORKSPACE_FORM);
      showToast?.(`工作空间 ${workspace.name} 已创建`, 'success');
    } catch (requestError) {
      const message = requestError.message || '工作空间创建失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setWorkspaceSubmitting(false);
    }
  };

  const handleLocalUploadSubmit = async event => {
    event.preventDefault();
    if (!localUploadFile || !localUploadModality) {
      setError('请选择本地文件和对应的数据模态。');
      return;
    }
    setLocalUploadSubmitting(true);
    setLocalUploadProgress(0);
    setError('');
    try {
      const result = await apiService.uploadAsset(
        localUploadFile,
        localUploadModality,
        selectedWorkspaceId,
        setLocalUploadProgress
      );
      if (result.asset) {
        setLastRegistered(result.asset);
      }
      setLocalUploadFile(null);
      if (localUploadInputRef.current) {
        localUploadInputRef.current.value = '';
      }
      await onRegistered();
      showToast?.(
        `${result.filename || '本地文件'} 已上传并登记为通用资产`,
        'success'
      );
    } catch (requestError) {
      const message = requestError.message || '本地资产上传失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setLocalUploadSubmitting(false);
    }
  };

  const handleSubmit = async event => {
    event.preventDefault();
    if (!form.name.trim() || !form.uri.trim() || !form.modality || !form.source_type) {
      setError('请完整填写名称、URI、数据模态和来源类型。');
      return;
    }

    setSubmitting(true);
    setError('');
    try {
      const asset = await apiService.registerAsset({
        name: form.name.trim(),
        uri: form.uri.trim(),
        modality: form.modality,
        source_type: form.source_type,
        workspace_id: selectedWorkspaceId,
        metadata: {}
      });
      setLastRegistered(asset);
      setForm(previous => ({
        ...previous,
        name: '',
        uri: ''
      }));
      showToast?.(`资产 ${asset.name} 已登记`, 'success');
      await onRegistered();
    } catch (requestError) {
      const message = requestError.message || '资产登记失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <section className="glass-panel bento-item dashboard-card asset-catalog-panel" aria-label="通用资产目录">
      <div className="asset-catalog-overview">
        <div className="asset-catalog-heading">
          <Database size={18} strokeWidth={2.3} aria-hidden="true" />
          <div>
            <h3>通用资产目录</h3>
            <p>统一登记图像、视频、音频、文本、点云、表格与文档引用。</p>
          </div>
        </div>

        <div className="asset-catalog-modality-list" aria-label="当前资产模态分布">
          {modalityEntries.length > 0 ? modalityEntries.map(([modality, count]) => (
            <div key={modality} className="asset-catalog-modality-item">
              <span>{modality}</span>
              <strong>{count}</strong>
            </div>
          )) : (
            <span className="asset-catalog-empty-copy">尚无已登记资产。</span>
          )}
        </div>

        <div className="asset-workspace-selector">
          <label>
            <span>数据工作空间</span>
            <select
              value={selectedWorkspaceId}
              onChange={event => setSelectedWorkspaceId(event.target.value)}
            >
              <option value="">全局资产池</option>
              {workspaces.map(workspace => (
                <option key={workspace.workspace_id} value={workspace.workspace_id}>
                  {workspace.name}
                </option>
              ))}
            </select>
          </label>
          <form onSubmit={handleWorkspaceSubmit}>
            <input
              name="name"
              value={workspaceForm.name}
              onChange={updateWorkspaceField}
              placeholder="新工作空间名称"
              disabled={workspaceSubmitting}
            />
            <input
              name="description"
              value={workspaceForm.description}
              onChange={updateWorkspaceField}
              placeholder="用途说明（可选）"
              disabled={workspaceSubmitting}
            />
            <button type="submit" className="btn-secondary" disabled={workspaceSubmitting}>
              {workspaceSubmitting ? <Loader2 size={13} className="spin" /> : <Plus size={13} />}
              创建
            </button>
          </form>
        </div>

        <form className="asset-local-upload-form" onSubmit={handleLocalUploadSubmit}>
          <div className="asset-catalog-form-title">
            <UploadCloud size={16} strokeWidth={2.3} aria-hidden="true" />
            <div>
              <strong>上传本地多模态文件</strong>
              <span>文件校验完成后自动进入当前工作空间和通用资产目录。</span>
            </div>
          </div>
          <div className="asset-local-upload-fields">
            <label>
              <span>数据模态</span>
              <select
                value={localUploadModality}
                onChange={event => {
                  setLocalUploadModality(event.target.value);
                  setLocalUploadFile(null);
                  if (localUploadInputRef.current) {
                    localUploadInputRef.current.value = '';
                  }
                }}
                disabled={loadingCapabilities || localUploadSubmitting}
              >
                {uploadModalities.map(modality => (
                  <option key={modality} value={modality}>{modality}</option>
                ))}
              </select>
            </label>
            <label>
              <span>本地文件</span>
              <input
                key={localUploadModality}
                ref={localUploadInputRef}
                type="file"
                accept={localUploadAccept || undefined}
                onChange={event => setLocalUploadFile(event.target.files?.[0] || null)}
                disabled={!localUploadModality || localUploadSubmitting}
              />
            </label>
          </div>
          <div className="asset-local-upload-meta">
            <span>
              {selectedUploadExtensions.length > 0
                ? `允许格式：${selectedUploadExtensions.join('、')}`
                : '当前模态未配置可上传格式'}
            </span>
            <em>{localUploadFile?.name || '尚未选择文件'}</em>
          </div>
          {localUploadSubmitting && (
            <div
              className="asset-local-upload-progress"
              role="progressbar"
              aria-valuemin="0"
              aria-valuemax="100"
              aria-valuenow={localUploadProgress}
            >
              <span style={{ width: `${localUploadProgress}%` }} />
              <em>{localUploadProgress}%</em>
            </div>
          )}
          <button
            type="submit"
            className="btn-premium-action asset-local-upload-submit"
            disabled={
              loadingCapabilities
              || localUploadSubmitting
              || !localUploadFile
              || !localUploadModality
            }
          >
            {localUploadSubmitting
              ? <Loader2 size={15} className="spin" aria-hidden="true" />
              : <UploadCloud size={15} aria-hidden="true" />}
            {localUploadSubmitting ? '正在上传' : '上传并登记'}
          </button>
        </form>

        {lastRegistered && (
          <div className="asset-catalog-success" role="status">
            <CheckCircle2 size={15} aria-hidden="true" />
            <span>{lastRegistered.name}</span>
            <code>{lastRegistered.asset_id}</code>
          </div>
        )}
      </div>

      <form className="asset-catalog-registration-form" onSubmit={handleSubmit}>
        <div className="asset-catalog-form-title">
          <Link2 size={16} strokeWidth={2.3} aria-hidden="true" />
          <div>
            <strong>登记外部资产引用</strong>
            <span>支持本地路径、对象存储 URI 或数据服务地址。</span>
          </div>
        </div>

        <label>
          <span>资产名称</span>
          <input
            name="name"
            value={form.name}
            onChange={updateField}
            placeholder="例如：客服录音批次 01"
            maxLength={255}
            disabled={submitting}
          />
        </label>

        <label>
          <span>存储 URI</span>
          <input
            name="uri"
            value={form.uri}
            onChange={updateField}
            placeholder="s3://bucket/data/sample.wav"
            disabled={submitting}
          />
        </label>

        <div className="asset-catalog-form-row">
          <label>
            <span>数据模态</span>
            <select
              name="modality"
              value={form.modality}
              onChange={updateField}
              disabled={loadingCapabilities || submitting}
            >
              {supportedModalities.map(modality => (
                <option key={modality} value={modality}>{modality}</option>
              ))}
            </select>
          </label>

          <label>
            <span>来源类型</span>
            <select
              name="source_type"
              value={form.source_type}
              onChange={updateField}
              disabled={loadingCapabilities || submitting}
            >
              {supportedSourceTypes.map(sourceType => (
                <option key={sourceType} value={sourceType}>{sourceType}</option>
              ))}
            </select>
          </label>
        </div>

        {error && (
          <div className="asset-catalog-error" role="alert">
            <AlertTriangle size={14} aria-hidden="true" />
            {error}
          </div>
        )}

        <button
          type="submit"
          className="btn-premium-action asset-catalog-submit"
          disabled={loadingCapabilities || submitting || !capabilities}
        >
          {submitting ? <Loader2 size={15} className="spin" aria-hidden="true" /> : <Plus size={15} aria-hidden="true" />}
          {submitting ? '正在登记' : '登记资产'}
        </button>
      </form>
      </section>
      <GenericAssetWorkbench
        capabilities={capabilities}
        workspaceId={selectedWorkspaceId}
        onChanged={onRegistered}
        showToast={showToast}
      />
    </>
  );
}
