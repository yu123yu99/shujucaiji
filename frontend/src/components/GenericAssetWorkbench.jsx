import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  GitBranch,
  Loader2,
  RefreshCw,
  Save,
  ShieldAlert,
  ShieldCheck,
  Square,
  CheckSquare2,
  WandSparkles
} from 'lucide-react';

import { apiService } from '../services/api';
import { parsePayloadObject, validateTemplatePayload } from '../utils/annotationPayload';
import AnnotationPayloadEditor from './asset/AnnotationPayloadEditor';
import GenericAssetJobQueue from './GenericAssetJobQueue';


const EMPTY_ANNOTATION = {
  annotation_type: '',
  label: '',
  payload: '{}'
};

const EMPTY_DERIVATION = {
  name: '',
  uri: '',
  modality: '',
  operator: '',
  version: '',
  parameters: '{}'
};

const EMPTY_STATUS_TRANSITIONS = {};
const EMPTY_ALLOWED_STATUSES = [];
const EMPTY_ANNOTATION_TEMPLATES = [];
const EMPTY_ANNOTATION_DEFAULTS = {};

const parseJsonObject = (value, fieldLabel) => {
  let parsed;
  try {
    parsed = JSON.parse(value || '{}');
  } catch {
    throw new Error(`${fieldLabel}必须是有效的 JSON。`);
  }
  if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') {
    throw new Error(`${fieldLabel}必须是 JSON 对象。`);
  }
  return parsed;
};

const getTemplateType = template => template?.annotation_type || '';

const stringifyTemplatePayload = template => JSON.stringify(template.payload_template || {}, null, 2);

const buildAnnotationTemplateForm = template => ({
  annotation_type: getTemplateType(template),
  label: '',
  payload: stringifyTemplatePayload(template)
});


export default function GenericAssetWorkbench({
  capabilities = null,
  workspaceId = '',
  onChanged = () => {},
  showToast
}) {
  const [assets, setAssets] = useState([]);
  const [selectedAssetId, setSelectedAssetId] = useState('');
  const [annotations, setAnnotations] = useState([]);
  const [qualityReport, setQualityReport] = useState(null);
  const [selectedBatchAssetIds, setSelectedBatchAssetIds] = useState([]);
  const [lineage, setLineage] = useState(null);
  const [annotationForm, setAnnotationForm] = useState(EMPTY_ANNOTATION);
  const [derivationForm, setDerivationForm] = useState(EMPTY_DERIVATION);
  const [targetStatus, setTargetStatus] = useState('');
  const [loading, setLoading] = useState(true);
  const [loadingDetails, setLoadingDetails] = useState(false);
  const [submitting, setSubmitting] = useState('');
  const [error, setError] = useState('');
  const [annotationPayloadValid, setAnnotationPayloadValid] = useState(true);

  const selectedAsset = useMemo(
    () => assets.find(asset => asset.asset_id === selectedAssetId) || null,
    [assets, selectedAssetId]
  );
  const selectedBatchAssetSet = useMemo(
    () => new Set(selectedBatchAssetIds),
    [selectedBatchAssetIds]
  );
  const qualityIssueAssetIds = useMemo(
    () => new Set(
      (qualityReport?.issues || []).map(issue => issue.asset_id).filter(Boolean)
    ),
    [qualityReport]
  );
  const statusTransitions = capabilities?.status_transitions || EMPTY_STATUS_TRANSITIONS;
  const batchMaxItems = capabilities?.annotation_quality?.batch_max_items || 0;
  const selectedModality = selectedAsset?.modality || '';
  const selectedStatus = selectedAsset?.status || '';
  const allowedStatuses = statusTransitions[selectedStatus] || EMPTY_ALLOWED_STATUSES;
  const allAnnotationTemplates = capabilities?.annotation_templates || EMPTY_ANNOTATION_TEMPLATES;
  const defaultAnnotationTypeByModality = (
    capabilities?.default_annotation_type_by_modality || EMPTY_ANNOTATION_DEFAULTS
  );
  const annotationTemplates = useMemo(
    () => allAnnotationTemplates.filter(template => {
      const modalities = template.modalities || [];
      return modalities.length === 0 || modalities.includes(selectedModality);
    }),
    [allAnnotationTemplates, selectedModality]
  );
  const defaultAnnotationTemplate = useMemo(() => {
    const preferredType = defaultAnnotationTypeByModality[selectedModality];
    return (
      annotationTemplates.find(template => getTemplateType(template) === preferredType)
      || annotationTemplates[0]
      || null
    );
  }, [annotationTemplates, defaultAnnotationTypeByModality, selectedModality]);
  const selectedAnnotationTemplate = useMemo(
    () => annotationTemplates.find(
      template => getTemplateType(template) === annotationForm.annotation_type
    ) || null,
    [annotationForm.annotation_type, annotationTemplates]
  );

  const loadAssets = useCallback(async preferredAssetId => {
    setLoading(true);
    try {
      const query = {
        workspace_id: workspaceId
      };
      const [response, quality] = await Promise.all([
        apiService.getAssets({ include_legacy: false, ...query }),
        apiService.getAssetAnnotationQuality(query)
      ]);
      const items = response.items || [];
      const availableAssetIds = new Set(items.map(item => item.asset_id));
      setAssets(items);
      setQualityReport(quality);
      setSelectedBatchAssetIds(previous => (
        previous.filter(assetId => availableAssetIds.has(assetId))
      ));
      setSelectedAssetId(previous => {
        const candidate = preferredAssetId || previous;
        return items.some(item => item.asset_id === candidate)
          ? candidate
          : items[0]?.asset_id || '';
      });
      setError('');
    } catch (requestError) {
      setError(requestError.message || '通用资产列表读取失败。');
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  const loadAssetDetails = useCallback(async assetId => {
    if (!assetId) {
      setAnnotations([]);
      setLineage(null);
      return;
    }
    setLoadingDetails(true);
    try {
      const [annotationRows, lineagePayload] = await Promise.all([
        apiService.getAssetAnnotations(assetId, { latest_only: false }),
        apiService.getAssetLineage(assetId)
      ]);
      setAnnotations(annotationRows || []);
      setLineage(lineagePayload);
      setError('');
    } catch (requestError) {
      setError(requestError.message || '资产标注与血缘读取失败。');
    } finally {
      setLoadingDetails(false);
    }
  }, []);

  useEffect(() => {
    loadAssets();
  }, [loadAssets]);

  useEffect(() => {
    loadAssetDetails(selectedAssetId);
  }, [loadAssetDetails, selectedAssetId]);

  useEffect(() => {
    setTargetStatus(allowedStatuses[0] || '');
    if (selectedModality) {
      setDerivationForm(previous => ({
        ...previous,
        modality: previous.modality || selectedModality
      }));
    }
    if (defaultAnnotationTemplate) {
      setAnnotationForm(previous => {
        const currentTemplateIsAllowed = annotationTemplates.some(
          template => getTemplateType(template) === previous.annotation_type
        );
        if (currentTemplateIsAllowed) {
          return previous;
        }
        return buildAnnotationTemplateForm(defaultAnnotationTemplate);
      });
    }
  }, [allowedStatuses, annotationTemplates, defaultAnnotationTemplate, selectedAssetId, selectedModality]);

  const updateAnnotationField = event => {
    const { name, value } = event.target;
    setAnnotationForm(previous => ({ ...previous, [name]: value }));
  };

  const applyAnnotationTemplate = template => {
    if (!template) {
      setAnnotationForm(EMPTY_ANNOTATION);
      return;
    }
    setAnnotationForm(buildAnnotationTemplateForm(template));
  };

  const handleAnnotationTemplateChange = event => {
    const nextType = event.target.value;
    const template = annotationTemplates.find(
      item => getTemplateType(item) === nextType
    );
    applyAnnotationTemplate(template);
  };

  const updateDerivationField = event => {
    const { name, value } = event.target;
    setDerivationForm(previous => ({ ...previous, [name]: value }));
  };

  const notifyChanged = async () => {
    await onChanged();
  };

  const resolveAnnotationPayload = () => {
    const payload = parsePayloadObject(annotationForm.payload);
    const validationErrors = validateTemplatePayload(selectedAnnotationTemplate, payload);
    if (validationErrors.length > 0) {
      throw new Error(validationErrors[0]);
    }
    return payload;
  };

  const handleProcessingJobChanged = useCallback(async () => {
    await Promise.all([
      loadAssets(selectedAssetId),
      loadAssetDetails(selectedAssetId),
      onChanged()
    ]);
  }, [loadAssetDetails, loadAssets, onChanged, selectedAssetId]);

  const handleAnnotationSubmit = async event => {
    event.preventDefault();
    if (!selectedAssetId || !annotationForm.annotation_type.trim()) {
      setError('请选择资产并填写标注类型。');
      return;
    }
    setSubmitting('annotation');
    try {
      const payload = resolveAnnotationPayload();
      await apiService.addAssetAnnotation(selectedAssetId, {
        annotation_type: annotationForm.annotation_type.trim(),
        label: annotationForm.label.trim() || null,
        payload,
        source: 'human'
      });
      setAnnotationForm(EMPTY_ANNOTATION);
      await Promise.all([
        loadAssets(selectedAssetId),
        loadAssetDetails(selectedAssetId),
        notifyChanged()
      ]);
      showToast?.('通用资产标注已保存', 'success');
    } catch (requestError) {
      const message = requestError.message || '通用资产标注保存失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setSubmitting('');
    }
  };

  const toggleBatchAsset = assetId => {
    const selected = selectedBatchAssetSet.has(assetId);
    if (!selected && batchMaxItems > 0 && selectedBatchAssetIds.length >= batchMaxItems) {
      const message = `单次最多选择 ${batchMaxItems} 个资产。`;
      setError(message);
      showToast?.(message, 'error');
      return;
    }
    setSelectedBatchAssetIds(previous => (
      selected
        ? previous.filter(item => item !== assetId)
        : [...previous, assetId]
    ));
  };

  const handleBatchAnnotationSubmit = async () => {
    if (!selectedBatchAssetIds.length || !annotationForm.annotation_type.trim()) {
      setError('请先选择资产并填写标注类型。');
      return;
    }
    setSubmitting('annotation-batch');
    try {
      const payload = resolveAnnotationPayload();
      const annotation = {
        annotation_type: annotationForm.annotation_type.trim(),
        label: annotationForm.label.trim() || null,
        payload,
        source: 'human'
      };
      const result = await apiService.addAssetAnnotationsBatch(
        selectedBatchAssetIds.map(assetId => ({ asset_id: assetId, annotation }))
      );
      setSelectedBatchAssetIds([]);
      await Promise.all([
        loadAssets(selectedAssetId),
        loadAssetDetails(selectedAssetId),
        notifyChanged()
      ]);
      showToast?.(`已原子保存 ${result.count || 0} 条标注`, 'success');
    } catch (requestError) {
      const message = requestError.message || '批量标注保存失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setSubmitting('');
    }
  };

  const handleStatusSubmit = async event => {
    event.preventDefault();
    if (!selectedAssetId || !targetStatus) return;
    setSubmitting('status');
    try {
      await apiService.updateAssetStatus(selectedAssetId, targetStatus);
      await Promise.all([loadAssets(selectedAssetId), notifyChanged()]);
      showToast?.('资产状态已更新', 'success');
    } catch (requestError) {
      const message = requestError.message || '资产状态更新失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setSubmitting('');
    }
  };

  const handleDerivationSubmit = async event => {
    event.preventDefault();
    if (
      !selectedAssetId
      || !derivationForm.name.trim()
      || !derivationForm.uri.trim()
      || !derivationForm.modality
      || !derivationForm.operator.trim()
    ) {
      setError('请完整填写处理结果名称、URI、模态和处理算子。');
      return;
    }
    setSubmitting('derivation');
    try {
      const parameters = parseJsonObject(derivationForm.parameters, '算子参数');
      const derived = await apiService.createAssetDerivation(selectedAssetId, {
        name: derivationForm.name.trim(),
        uri: derivationForm.uri.trim(),
        modality: derivationForm.modality,
        metadata: {},
        operation: {
          name: derivationForm.operator.trim(),
          version: derivationForm.version.trim() || null,
          parameters,
          metrics: {}
        }
      });
      setDerivationForm({
        ...EMPTY_DERIVATION,
        modality: derived.modality || selectedAsset?.modality || ''
      });
      await Promise.all([loadAssets(derived.asset_id), notifyChanged()]);
      showToast?.('处理结果已登记为派生资产', 'success');
    } catch (requestError) {
      const message = requestError.message || '处理结果登记失败。';
      setError(message);
      showToast?.(message, 'error');
    } finally {
      setSubmitting('');
    }
  };

  return (
    <section className="glass-panel bento-item dashboard-card generic-asset-workbench" aria-label="通用资产标注工作台">
      <div className="generic-asset-workbench-head">
        <div>
          <span className="dashboard-card-kicker">ASSET WORKBENCH</span>
          <h3>通用资产处理与标注</h3>
          <p>选择任意模态资产，推进处理状态、保存结构化标注或登记派生结果。</p>
        </div>
        <button
          type="button"
          className="btn-secondary generic-asset-refresh"
          onClick={() => loadAssets(selectedAssetId)}
          disabled={loading}
        >
          <RefreshCw size={14} className={loading ? 'spin' : ''} aria-hidden="true" />
          刷新
        </button>
      </div>

      {error && (
        <div className="asset-catalog-error" role="alert">
          <AlertTriangle size={14} aria-hidden="true" />
          {error}
        </div>
      )}

      {qualityReport && (
        <section className="generic-asset-quality-panel" aria-label="标注质量门禁">
          <div className="generic-asset-quality-heading">
            {qualityReport.invalid_assets > 0 ? (
              <ShieldAlert size={17} aria-hidden="true" />
            ) : (
              <ShieldCheck size={17} aria-hidden="true" />
            )}
            <div>
              <strong>标注质量门禁</strong>
              <span>
                {qualityReport.invalid_assets > 0
                  ? '未通过项不会进入 Manifest、数据集版本或训练准备。'
                  : '当前已标注资产均满足训练数据交付要求。'}
              </span>
            </div>
          </div>
          <div className="generic-asset-quality-metrics">
            <div><span>已标注资产</span><strong>{qualityReport.annotated_assets || 0}</strong></div>
            <div><span>质量通过</span><strong>{qualityReport.valid_assets || 0}</strong></div>
            <div><span>阻断资产</span><strong>{qualityReport.invalid_assets || 0}</strong></div>
            <div><span>问题总数</span><strong>{qualityReport.issue_count || 0}</strong></div>
          </div>
          {(qualityReport.issues || []).length > 0 && (
            <div className="generic-asset-quality-issues">
              {(qualityReport.issues || []).slice(0, 6).map((issue, index) => (
                <button
                  type="button"
                  key={`${issue.asset_id}-${issue.annotation_id}-${issue.code}-${index}`}
                  onClick={() => setSelectedAssetId(issue.asset_id)}
                >
                  <span>{issue.code}</span>
                  <strong>{issue.message}</strong>
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      <div className="generic-asset-workbench-grid">
        <div className="generic-asset-list" aria-label="通用资产列表">
          <div className="generic-asset-batch-toolbar">
            <span>批量选择 {selectedBatchAssetIds.length}/{batchMaxItems || '—'}</span>
            <button
              type="button"
              onClick={() => setSelectedBatchAssetIds([])}
              disabled={selectedBatchAssetIds.length === 0}
            >
              清空
            </button>
          </div>
          {loading && assets.length === 0 ? (
            <span className="generic-asset-empty"><Loader2 size={15} className="spin" />正在读取资产...</span>
          ) : assets.length === 0 ? (
            <span className="generic-asset-empty">尚无通用资产，请先在上方登记。</span>
          ) : assets.map(asset => (
            <div
              className={`generic-asset-list-row ${qualityIssueAssetIds.has(asset.asset_id) ? 'has-quality-issue' : ''}`}
              key={asset.asset_id}
            >
              <button
                type="button"
                className={`generic-asset-batch-toggle ${selectedBatchAssetSet.has(asset.asset_id) ? 'is-selected' : ''}`}
                onClick={() => toggleBatchAsset(asset.asset_id)}
                aria-label={`${selectedBatchAssetSet.has(asset.asset_id) ? '取消选择' : '选择'} ${asset.name}`}
                aria-pressed={selectedBatchAssetSet.has(asset.asset_id)}
              >
                {selectedBatchAssetSet.has(asset.asset_id)
                  ? <CheckSquare2 size={15} aria-hidden="true" />
                  : <Square size={15} aria-hidden="true" />}
              </button>
              <button
                type="button"
                className={`generic-asset-list-item ${asset.asset_id === selectedAssetId ? 'is-active' : ''}`}
                onClick={() => setSelectedAssetId(asset.asset_id)}
              >
                <span className="generic-asset-list-title">
                  <strong>{asset.name}</strong>
                  <em>{asset.modality}</em>
                </span>
                <span>
                  {asset.status} · {asset.lifecycle_stage}
                  {qualityIssueAssetIds.has(asset.asset_id) ? ' · 质量阻断' : ''}
                </span>
              </button>
            </div>
          ))}
        </div>

        <div className="generic-asset-editor">
          {!selectedAsset ? (
            <div className="generic-asset-empty">选择一个资产后开始处理或标注。</div>
          ) : (
            <>
              <div className="generic-asset-selection">
                <div>
                  <span>{selectedAsset.modality} · {selectedAsset.source_type}</span>
                  <strong>{selectedAsset.name}</strong>
                  <code>{selectedAsset.uri}</code>
                </div>
                <span className={`generic-asset-status is-${selectedAsset.status}`}>
                  {selectedAsset.status}
                </span>
              </div>

              <form className="generic-asset-status-form" onSubmit={handleStatusSubmit}>
                <label>
                  <span>推进状态</span>
                  <select
                    value={targetStatus}
                    onChange={event => setTargetStatus(event.target.value)}
                    disabled={allowedStatuses.length === 0 || submitting === 'status'}
                  >
                    {allowedStatuses.map(status => (
                      <option key={status} value={status}>{status}</option>
                    ))}
                  </select>
                </label>
                <button type="submit" className="btn-secondary" disabled={!targetStatus || submitting === 'status'}>
                  {submitting === 'status' ? <Loader2 size={14} className="spin" /> : <CheckCircle2 size={14} />}
                  更新状态
                </button>
              </form>

              <div className="generic-asset-lineage">
                <GitBranch size={15} aria-hidden="true" />
                <span>上游 {lineage?.ancestors?.length || 0}</span>
                <span>下游 {lineage?.descendants?.length || 0}</span>
                {loadingDetails && <Loader2 size={13} className="spin" aria-label="正在读取血缘" />}
              </div>

              <GenericAssetJobQueue
                selectedAssetId={selectedAssetId}
                selectedBatchAssetIds={selectedBatchAssetIds}
                selectedModality={selectedModality}
                workspaceId={workspaceId}
                capabilities={capabilities}
                onChanged={handleProcessingJobChanged}
                showToast={showToast}
              />

              <div className="generic-asset-forms">
                <form className="generic-asset-annotation-form" onSubmit={handleAnnotationSubmit}>
                  <div className="generic-asset-form-heading">
                    <FileText size={15} />
                    <strong>结构化标注</strong>
                  </div>
                  {annotationTemplates.length > 0 && (
                    <label>
                      <span>标注模板</span>
                      <select
                        name="annotation_type"
                        value={selectedAnnotationTemplate ? annotationForm.annotation_type : ''}
                        onChange={handleAnnotationTemplateChange}
                      >
                        <option value="">自定义类型</option>
                        {annotationTemplates.map(template => (
                          <option key={getTemplateType(template)} value={getTemplateType(template)}>
                            {template.label || getTemplateType(template)}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {selectedAnnotationTemplate && (
                    <div className="generic-asset-template-hint">
                      <span>{selectedAnnotationTemplate.description || '按该模板保存结构化标注。'}</span>
                      <em>
                        必填字段：
                        {(selectedAnnotationTemplate.required_payload_fields || []).join('、') || '无'}
                      </em>
                    </div>
                  )}
                  <div className="generic-asset-inline-fields">
                    <label>
                      <span>标注类型</span>
                      <input name="annotation_type" value={annotationForm.annotation_type} onChange={updateAnnotationField} placeholder="transcript / intent / tags" />
                    </label>
                    <label>
                      <span>标签</span>
                      <input name="label" value={annotationForm.label} onChange={updateAnnotationField} placeholder="可选标签" />
                    </label>
                  </div>
                  <AnnotationPayloadEditor
                    template={selectedAnnotationTemplate}
                    value={annotationForm.payload}
                    onChange={payload => setAnnotationForm(previous => ({ ...previous, payload }))}
                    onValidityChange={setAnnotationPayloadValid}
                  />
                  <div className="generic-asset-annotation-actions">
                    <button
                      type="submit"
                      className="btn-premium-action"
                      disabled={!annotationPayloadValid || submitting === 'annotation'}
                    >
                      {submitting === 'annotation' ? <Loader2 size={14} className="spin" /> : <Save size={14} />}
                      保存标注
                    </button>
                    <button
                      type="button"
                      className="btn-secondary"
                      onClick={handleBatchAnnotationSubmit}
                      disabled={
                        !annotationPayloadValid
                        || selectedBatchAssetIds.length === 0
                        || submitting === 'annotation-batch'
                      }
                    >
                      {submitting === 'annotation-batch' ? <Loader2 size={14} className="spin" /> : <CheckSquare2 size={14} />}
                      批量保存标注 ({selectedBatchAssetIds.length})
                    </button>
                  </div>
                </form>

                <form className="generic-asset-derivation-form" onSubmit={handleDerivationSubmit}>
                  <div className="generic-asset-form-heading">
                    <WandSparkles size={15} />
                    <strong>登记处理结果</strong>
                  </div>
                  <div className="generic-asset-inline-fields">
                    <label>
                      <span>结果名称</span>
                      <input name="name" value={derivationForm.name} onChange={updateDerivationField} placeholder="normalized-output" />
                    </label>
                    <label>
                      <span>输出模态</span>
                      <select name="modality" value={derivationForm.modality} onChange={updateDerivationField}>
                        {(capabilities?.supported_modalities || []).map(modality => (
                          <option key={modality} value={modality}>{modality}</option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <label>
                    <span>输出 URI</span>
                    <input name="uri" value={derivationForm.uri} onChange={updateDerivationField} placeholder="s3://bucket/processed/output" />
                  </label>
                  <div className="generic-asset-inline-fields">
                    <label>
                      <span>处理算子</span>
                      <input name="operator" value={derivationForm.operator} onChange={updateDerivationField} placeholder="normalize_text" />
                    </label>
                    <label>
                      <span>算子版本</span>
                      <input name="version" value={derivationForm.version} onChange={updateDerivationField} placeholder="1.0" />
                    </label>
                  </div>
                  <label>
                    <span>算子参数 JSON</span>
                    <textarea name="parameters" value={derivationForm.parameters} onChange={updateDerivationField} rows={3} spellCheck="false" />
                  </label>
                  <button type="submit" className="btn-premium-action" disabled={submitting === 'derivation'}>
                    {submitting === 'derivation' ? <Loader2 size={14} className="spin" /> : <GitBranch size={14} />}
                    登记派生资产
                  </button>
                </form>
              </div>

              <div className="generic-asset-annotation-history">
                <div className="generic-asset-form-heading">
                  <FileText size={15} />
                  <strong>标注历史</strong>
                  <span>{annotations.length}</span>
                </div>
                {annotations.length === 0 ? (
                  <span className="generic-asset-empty">该资产尚无标注。</span>
                ) : annotations.slice(0, 12).map(annotation => (
                  <div className="generic-asset-annotation-item" key={`${annotation.id}-${annotation.version}`}>
                    <span>{annotation.annotation_type} · v{annotation.version}</span>
                    <strong>{annotation.label || '无标签'}</strong>
                    <code>{JSON.stringify(annotation.payload)}</code>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
