import {
  Database,
  GitBranch,
  RefreshCw,
  ShieldAlert,
  ShieldCheck
} from 'lucide-react';
import { DATASET_EXPORT_FORMATS } from '../config/datasetExports';

const getDatasetVersionSampleCount = (version) => (
  version?.summary?.sample_count
  ?? version?.readiness?.sample_count
  ?? version?.sample_count
  ?? 0
);

const getDatasetVersionExportFormat = (version) => (
  version?.summary?.export_format
  || version?.readiness?.export_format
  || version?.export_format
  || '未导出'
);

const getDatasetVersionLabel = (version) => (
  version?.name || version?.version_id || '未命名版本'
);

const getDatasetVersionSourceLabel = (sourceType) => {
  const labels = {
    current_dataset: '当前标注库',
    pipeline: '流水线快照',
    unknown: '未知来源'
  };
  return labels[sourceType] || sourceType || labels.unknown;
};

const getDatasetModalityLabel = (modality) => {
  const labels = {
    image: '图像',
    video: '视频',
    audio: '音频',
    text: '文本',
    document: '文档',
    binary: '二进制',
    table: '表格',
    tabular: '表格',
    lidar: '点云',
    pointcloud: '点云',
    point_cloud: '点云',
    mixed: '混合模态'
  };
  return labels[modality] || modality || '未记录';
};

const getDatasetVersionLineageStageLabel = (stageKey) => {
  const labels = {
    crawl: '采集',
    extract_frames: '抽帧',
    register: '入库',
    processing: '处理',
    prelabel: '预标注',
    export: '导出',
    current_dataset: '当前标注库',
    dataset_version: '版本固化',
    training_readiness: '交付就绪'
  };
  return labels[stageKey] || stageKey || '阶段';
};

const getDistributionEntries = (distribution) => (
  Object.entries(distribution || {})
    .filter(([name]) => String(name || '').trim())
    .sort(([leftName, leftCount], [rightName, rightCount]) => (
      Number(rightCount || 0) - Number(leftCount || 0)
      || String(leftName).localeCompare(String(rightName))
    ))
);

function DistributionChips({ distribution, emptyText }) {
  const entries = getDistributionEntries(distribution);
  if (entries.length === 0) {
    return <span className="model-dataset-version-chip is-muted">{emptyText}</span>;
  }
  return entries.map(([name, count]) => (
    <span className="model-dataset-version-chip" key={`${name}-${count}`}>
      {getDatasetModalityLabel(name)} · {count}
    </span>
  ));
}

const formatPackageBytes = (value) => {
  const bytes = Number(value || 0);
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

function PackageVerification({ summary }) {
  const verification = summary?.export_artifact?.verification;
  const packageVerified = summary?.readiness?.package_verified === true;
  const status = verification?.valid
    ? '验收通过'
    : verification
      ? '验收失败'
      : '尚未验收';
  const stateClass = verification?.valid
    ? 'is-valid'
    : verification
      ? 'is-invalid'
      : 'is-missing';
  const firstError = verification?.errors?.[0];

  return (
    <div className={`model-dataset-package-verification ${stateClass}`}>
      <div className="model-dataset-package-verification-head">
        {verification?.valid
          ? <ShieldCheck size={16} aria-hidden="true" />
          : <ShieldAlert size={16} aria-hidden="true" />}
        <div>
          <span>数据包验收</span>
          <strong>{status}</strong>
        </div>
        <em>{packageVerified ? '允许交付' : '阻止交付'}</em>
      </div>
      <div className="model-dataset-package-verification-grid">
        <div>
          <span>SHA-256</span>
          <code title={verification?.sha256 || ''}>
            {verification?.sha256 ? `${verification.sha256.slice(0, 16)}…` : '—'}
          </code>
        </div>
        <div><span>归档条目</span><strong>{verification?.entry_count ?? '—'}</strong></div>
        <div><span>压缩包大小</span><strong>{formatPackageBytes(verification?.size_bytes)}</strong></div>
      </div>
      {firstError ? (
        <p>{firstError.message || firstError.code || '数据包验收失败。'}</p>
      ) : null}
    </div>
  );
}

function HandoffManifest({ summary }) {
  const handoff = summary?.handoff_artifact || {};
  const stateClass = handoff.exists ? 'is-ready' : 'is-missing';
  const platformTrainingState = handoff.in_platform_training === true
    ? '平台内训练'
    : '仅准备交付';

  return (
    <div className={`model-dataset-handoff-manifest ${stateClass}`}>
      <div>
        <span>训练交付清单</span>
        <strong>{handoff.exists ? '已生成' : '未生成'}</strong>
      </div>
      <div>
        <span>Schema</span>
        <strong>{handoff.schema_version || '—'}</strong>
      </div>
      <div>
        <span>文件</span>
        <code title={handoff.path || ''}>{handoff.filename || '—'}</code>
      </div>
      <div>
        <span>用途</span>
        <strong title={handoff.purpose || ''}>{handoff.purpose || '—'}</strong>
      </div>
      <div>
        <span>平台角色</span>
        <strong title={handoff.platform_role || ''}>{handoff.platform_role || '—'}</strong>
      </div>
      <div>
        <span>平台内训练</span>
        <strong>{platformTrainingState}</strong>
      </div>
    </div>
  );
}

export default function DatasetVersionRegistry({
  datasetWorkspaces,
  datasetWorkspacesStatus,
  datasetWorkspacesError,
  selectedDatasetWorkspaceId,
  onDatasetWorkspaceChange,
  datasetVersions,
  datasetVersionsStatus,
  datasetVersionsError,
  selectedDatasetVersion,
  selectedDatasetVersionId,
  setSelectedDatasetVersionId,
  datasetVersionExportFormat,
  datasetVersionExportLocked,
  setDatasetVersionExportFormat,
  creatingDatasetVersion,
  datasetVersionSummary,
  datasetVersionLineage,
  datasetVersionSummaryStatus,
  datasetVersionSummaryError,
  datasetVersionLineageError,
  loadDatasetVersions,
  handleCreateDatasetVersionFromCurrentDataset
}) {
  return (
    <section className="model-dataset-version-panel" data-workflow-section="dataset_versions">
      <div className="training-preparation-section-head">
        <div>
          <span>数据集版本</span>
          <h3>固化并选择交付版本</h3>
        </div>
        <button type="button" className="training-preparation-icon-button" onClick={loadDatasetVersions}>
          <RefreshCw size={15} aria-hidden="true" />
          <span>刷新版本</span>
        </button>
      </div>

      <label className="model-dataset-workspace-control">
        <span>版本工作空间</span>
        <select
          className="input-field"
          aria-label="版本工作空间"
          value={selectedDatasetWorkspaceId}
          disabled={datasetWorkspacesStatus === 'loading'}
          onChange={(event) => onDatasetWorkspaceChange(event.target.value)}
        >
          <option value="">全局数据集版本</option>
          {datasetWorkspaces.map((workspace) => (
            <option key={workspace.workspace_id} value={workspace.workspace_id}>
              {workspace.name}
            </option>
          ))}
        </select>
      </label>
      {datasetWorkspacesError ? (
        <p className="training-preparation-error">{datasetWorkspacesError}</p>
      ) : null}

      <div className="model-dataset-version-actions">
        <select
          className="input-field"
          value={datasetVersionExportFormat}
          disabled={datasetVersionExportLocked}
          onChange={(event) => setDatasetVersionExportFormat(event.target.value)}
        >
          {DATASET_EXPORT_FORMATS.map((format) => (
            <option key={format.key} value={format.key}>{format.label}</option>
          ))}
        </select>
        <button
          type="button"
          onClick={handleCreateDatasetVersionFromCurrentDataset}
          disabled={creatingDatasetVersion}
        >
          <Database size={15} aria-hidden="true" />
          {creatingDatasetVersion
            ? '正在固化'
            : selectedDatasetWorkspaceId ? '固化当前工作空间' : '固化当前标注库'}
        </button>
      </div>
      {datasetVersionExportLocked ? (
        <p className="model-dataset-workspace-hint">
          {selectedDatasetWorkspaceId
            ? '工作空间版本统一使用通用 Manifest，以保留多模态资产、标注和来源信息。'
            : '通用数据包统一使用 Manifest，以保留多模态资产、标注和来源信息。'}
        </p>
      ) : null}

      <select
        className="input-field training-preparation-version-select"
        value={selectedDatasetVersionId}
        onChange={(event) => setSelectedDatasetVersionId(event.target.value)}
      >
        <option value="">
          {selectedDatasetWorkspaceId ? '工作空间当前数据（待固化）' : '使用当前标注库'}
        </option>
        {datasetVersions.map((version) => (
          <option key={version.version_id} value={version.version_id}>
            {getDatasetVersionLabel(version)} · {getDatasetVersionSampleCount(version)} 样本 · {getDatasetVersionExportFormat(version)}
          </option>
        ))}
      </select>

      {datasetVersionsStatus === 'loading' && <p className="training-preparation-muted">正在加载数据集版本...</p>}
      {datasetVersionsStatus === 'ready' && datasetVersions.length === 0 && (
        <p className="training-preparation-muted">
          {selectedDatasetWorkspaceId
            ? '该工作空间暂无固化版本，可以先创建通用 Manifest。'
            : '暂无固化版本，可以先从当前标注库创建。'}
        </p>
      )}
      {datasetVersionsError && <p className="training-preparation-error">{datasetVersionsError}</p>}

      {selectedDatasetVersion && (
        <div className="model-dataset-version-summary">
          <div><span>版本</span><strong>{selectedDatasetVersion.version_id}</strong></div>
          <div><span>样本</span><strong>{getDatasetVersionSampleCount(selectedDatasetVersion)}</strong></div>
          <div><span>格式</span><strong>{getDatasetVersionExportFormat(selectedDatasetVersion)}</strong></div>
          <div><span>状态</span><strong className={selectedDatasetVersion.training_ready ? 'is-ready' : 'is-blocked'}>{selectedDatasetVersion.training_ready ? '可交付' : '未就绪'}</strong></div>
        </div>
      )}

      <div className={`model-dataset-version-detail is-${datasetVersionSummaryStatus}`}>
        {datasetVersionSummaryStatus === 'loading' && <p className="training-preparation-muted">正在读取版本摘要...</p>}
        {datasetVersionSummaryError && <p className="training-preparation-error">{datasetVersionSummaryError}</p>}
        {datasetVersionSummary && (
          <>
            <div className="model-dataset-version-detail-grid">
              <div><span>样本</span><strong>{datasetVersionSummary.sample_count ?? 0}</strong></div>
              <div><span>标注</span><strong>{datasetVersionSummary.annotation_count ?? 0}</strong></div>
              <div><span>格式</span><strong>{datasetVersionSummary.export_format || '未导出'}</strong></div>
              <div><span>来源</span><strong>{getDatasetVersionSourceLabel(datasetVersionSummary.source_type)}</strong></div>
              <div><span>导出包</span><strong>{datasetVersionSummary.export_artifact?.exists ? '存在' : '缺失'}</strong></div>
              <div><span>交付清单</span><strong>{datasetVersionSummary.handoff_artifact?.exists ? '存在' : '缺失'}</strong></div>
              <div><span>交付</span><strong>{datasetVersionSummary.training_ready ? '就绪' : '未就绪'}</strong></div>
            </div>
            <PackageVerification summary={datasetVersionSummary} />
            <HandoffManifest summary={datasetVersionSummary} />
            <div className="model-dataset-version-chip-row">
              <span>数据模态</span>
              <DistributionChips distribution={datasetVersionSummary.modality_distribution} emptyText="暂无模态分布" />
            </div>
            <div className="model-dataset-version-chip-row">
              <span>标签分布</span>
              <DistributionChips distribution={datasetVersionSummary.label_distribution} emptyText="暂无标签分布" />
            </div>
          </>
        )}
      </div>

      {datasetVersionLineage && (
        <div className="model-dataset-version-lineage">
          <div className="model-dataset-version-lineage-head">
            <span><GitBranch size={14} aria-hidden="true" />数据谱系</span>
            <strong>{getDatasetVersionSourceLabel(datasetVersionLineage.source?.type)}</strong>
          </div>
          <div className="model-dataset-version-lineage-steps">
            {(datasetVersionLineage.stages || []).slice(0, 8).map((stage) => (
              <span
                className={`model-dataset-version-lineage-step is-${stage.status || 'unknown'}`}
                key={`${stage.key}-${stage.timestamp || stage.message || stage.status}`}
                title={stage.message || stage.key}
              >
                {getDatasetVersionLineageStageLabel(stage.key)}
              </span>
            ))}
          </div>
          <div className="model-dataset-version-lineage-context">
            <div>
              <span>来源工作空间</span>
              <strong title={datasetVersionLineage.source?.workspace_id || datasetVersionLineage.workspace_id || ''}>
                {datasetVersionLineage.source?.workspace_id || datasetVersionLineage.workspace_id || '全局数据集'}
              </strong>
            </div>
            <div>
              <span>来源模态</span>
              <strong>{getDatasetModalityLabel(datasetVersionLineage.source?.media_type)}</strong>
            </div>
            <div>
              <span>导出格式</span>
              <strong>
                {datasetVersionLineage.request?.export_format
                  || datasetVersionLineage.summary?.export_format
                  || '未记录'}
              </strong>
            </div>
          </div>
          <div className="model-dataset-version-chip-row">
            <span>模态分布</span>
            <DistributionChips
              distribution={datasetVersionLineage.source?.modality_distribution || datasetVersionLineage.summary?.modality_distribution}
              emptyText="暂无模态分布"
            />
          </div>
          <div className="model-dataset-version-lineage-meta">
            <span>清单：{datasetVersionLineage.artifacts?.manifest?.available ? '可追溯' : '缺失'}</span>
            <span>算子：{datasetVersionLineage.request?.pipeline_operator_count ?? 0}</span>
            <span>预标注：{datasetVersionLineage.request?.prelabel?.task_type || '未启用'}</span>
          </div>
        </div>
      )}
      {datasetVersionLineageError && <p className="training-preparation-error">{datasetVersionLineageError}</p>}
    </section>
  );
}
