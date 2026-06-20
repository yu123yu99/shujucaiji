import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Box,
  CheckCircle2,
  PackageCheck,
  RefreshCw,
  UploadCloud
} from 'lucide-react';
import { apiService } from '../services/api';
import { DEFAULT_ANNOTATION_LABEL } from '../config/annotationTasks';
import { DEFAULT_DATASET_VERSION_EXPORT_FORMAT } from '../config/datasetExports';
import {
  DEFAULT_TRAINING_PREPARATION_TASK,
  GENERIC_TRAINING_PREPARATION_EXPORT_FORMAT,
  GENERIC_TRAINING_PREPARATION_TASK,
  getTrainingPreparationTaskConfig,
  TRAINING_PREP_TASKS
} from '../config/trainingPreparationTasks';
import { useWorkflowTargetFocus } from '../hooks/useWorkflowTargetFocus';
import DatasetVersionRegistry from './DatasetVersionRegistry';
import TrainingReadinessMetrics from './TrainingReadinessMetrics';
import './ModelTab.css';

const createDefaultLabelMapRows = () => [{
  name: DEFAULT_ANNOTATION_LABEL,
  id: 0
}];

const buildLabelMap = (rows) => rows.reduce((result, row) => {
  const name = row.name?.trim();
  const id = Number.parseInt(row.id, 10);
  if (name && Number.isInteger(id) && id >= 0) {
    result[name] = id;
  }
  return result;
}, {});

export default function ModelTab({ showToast }) {
  const fileInputRef = useRef(null);
  const datasetVersionsRequestIdRef = useRef(0);
  const datasetWorkspacesRequestIdRef = useRef(0);
  const [taskType, setTaskType] = useState(DEFAULT_TRAINING_PREPARATION_TASK);
  const [labelMapRows, setLabelMapRows] = useState(createDefaultLabelMapRows);
  const [readinessStatus, setReadinessStatus] = useState('idle');
  const [readinessReport, setReadinessReport] = useState(null);
  const [readinessError, setReadinessError] = useState('');
  const [handoffChecking, setHandoffChecking] = useState(false);

  const [datasetVersions, setDatasetVersions] = useState([]);
  const [datasetVersionsStatus, setDatasetVersionsStatus] = useState('idle');
  const [datasetVersionsError, setDatasetVersionsError] = useState('');
  const [datasetWorkspaces, setDatasetWorkspaces] = useState([]);
  const [datasetWorkspacesStatus, setDatasetWorkspacesStatus] = useState('idle');
  const [datasetWorkspacesError, setDatasetWorkspacesError] = useState('');
  const [selectedDatasetWorkspaceId, setSelectedDatasetWorkspaceId] = useState('');
  const [selectedDatasetVersionId, setSelectedDatasetVersionId] = useState('');
  const [datasetVersionExportFormat, setDatasetVersionExportFormat] = useState(
    GENERIC_TRAINING_PREPARATION_EXPORT_FORMAT
  );
  const [creatingDatasetVersion, setCreatingDatasetVersion] = useState(false);
  const [datasetVersionSummary, setDatasetVersionSummary] = useState(null);
  const [datasetVersionLineage, setDatasetVersionLineage] = useState(null);
  const [datasetVersionSummaryStatus, setDatasetVersionSummaryStatus] = useState('idle');
  const [datasetVersionSummaryError, setDatasetVersionSummaryError] = useState('');
  const [datasetVersionLineageError, setDatasetVersionLineageError] = useState('');

  const [modelsList, setModelsList] = useState([]);
  const [modelsStatus, setModelsStatus] = useState('idle');
  const [modelsError, setModelsError] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);

  const parsedLabelMap = useMemo(() => buildLabelMap(labelMapRows), [labelMapRows]);
  const selectedTaskConfig = getTrainingPreparationTaskConfig(taskType);
  const requiresLabelMap = selectedTaskConfig.requiresLabelMap;
  const isGenericTask = taskType === GENERIC_TRAINING_PREPARATION_TASK;
  const selectedDatasetVersion = useMemo(
    () => datasetVersions.find((version) => version.version_id === selectedDatasetVersionId) || null,
    [datasetVersions, selectedDatasetVersionId]
  );
  const selectedDatasetWorkspace = useMemo(
    () => datasetWorkspaces.find(
      (workspace) => workspace.workspace_id === selectedDatasetWorkspaceId
    ) || null,
    [datasetWorkspaces, selectedDatasetWorkspaceId]
  );

  const requestReadiness = useCallback(
    () => apiService.getTrainingDataReadiness(
      taskType,
      requiresLabelMap ? parsedLabelMap : {},
      selectedDatasetVersionId,
      selectedDatasetWorkspaceId
    ),
    [
      parsedLabelMap,
      requiresLabelMap,
      selectedDatasetVersionId,
      selectedDatasetWorkspaceId,
      taskType
    ]
  );

  const loadDatasetVersions = useCallback(async () => {
    const requestId = datasetVersionsRequestIdRef.current + 1;
    datasetVersionsRequestIdRef.current = requestId;
    setDatasetVersionsStatus('loading');
    setDatasetVersionsError('');
    try {
      const versions = await apiService.getDatasetVersions(selectedDatasetWorkspaceId
        ? { workspace_id: selectedDatasetWorkspaceId }
        : {});
      if (requestId !== datasetVersionsRequestIdRef.current) return;
      setDatasetVersions(Array.isArray(versions) ? versions : []);
      setDatasetVersionsStatus('ready');
    } catch (error) {
      if (requestId !== datasetVersionsRequestIdRef.current) return;
      setDatasetVersions([]);
      setDatasetVersionsStatus('error');
      setDatasetVersionsError(error.message || '数据集版本列表读取失败');
    }
  }, [selectedDatasetWorkspaceId]);

  const loadDatasetWorkspaces = useCallback(async () => {
    const requestId = datasetWorkspacesRequestIdRef.current + 1;
    datasetWorkspacesRequestIdRef.current = requestId;
    setDatasetWorkspacesStatus('loading');
    setDatasetWorkspacesError('');
    try {
      const response = await apiService.getAssetWorkspaces({ status: 'active' });
      if (requestId !== datasetWorkspacesRequestIdRef.current) return;
      const workspaces = Array.isArray(response?.items) ? response.items : [];
      setDatasetWorkspaces(workspaces);
      setSelectedDatasetWorkspaceId((current) => (
        current && !workspaces.some((workspace) => workspace.workspace_id === current)
          ? ''
          : current
      ));
      setDatasetWorkspacesStatus('ready');
    } catch (error) {
      if (requestId !== datasetWorkspacesRequestIdRef.current) return;
      setDatasetWorkspaces([]);
      setDatasetWorkspacesStatus('error');
      setDatasetWorkspacesError(error.message || '数据工作空间列表读取失败');
    }
  }, []);

  const loadModelsList = useCallback(async () => {
    setModelsStatus('loading');
    setModelsError('');
    try {
      const models = await apiService.getModels();
      setModelsList(Array.isArray(models) ? models : []);
      setModelsStatus('ready');
    } catch (error) {
      setModelsList([]);
      setModelsStatus('error');
      setModelsError(error.message || '预标注模型资产读取失败');
    }
  }, []);

  useEffect(() => {
    loadDatasetWorkspaces();
    loadModelsList();
  }, [loadDatasetWorkspaces, loadModelsList]);

  useEffect(() => {
    loadDatasetVersions();
  }, [loadDatasetVersions]);

  useEffect(() => {
    let cancelled = false;
    if (!selectedDatasetVersionId) {
      setDatasetVersionSummary(null);
      setDatasetVersionLineage(null);
      setDatasetVersionSummaryStatus('idle');
      setDatasetVersionSummaryError('');
      setDatasetVersionLineageError('');
      return undefined;
    }

    const loadVersionDetails = async () => {
      setDatasetVersionSummaryStatus('loading');
      setDatasetVersionSummaryError('');
      setDatasetVersionLineageError('');
      try {
        const [summary, lineage] = await Promise.all([
          apiService.getDatasetVersionTrainingSummary(selectedDatasetVersionId),
          apiService.getDatasetVersionLineageSummary(selectedDatasetVersionId)
        ]);
        if (!cancelled) {
          setDatasetVersionSummary(summary);
          setDatasetVersionLineage(lineage);
          setDatasetVersionSummaryStatus('ready');
        }
      } catch (error) {
        if (!cancelled) {
          setDatasetVersionSummary(null);
          setDatasetVersionLineage(null);
          setDatasetVersionSummaryStatus('error');
          setDatasetVersionSummaryError(error.message || '数据集版本摘要读取失败');
          setDatasetVersionLineageError(error.message || '数据集版本谱系读取失败');
        }
      }
    };

    loadVersionDetails();
    return () => {
      cancelled = true;
    };
  }, [selectedDatasetVersionId]);

  useEffect(() => {
    let cancelled = false;
    if (requiresLabelMap && selectedDatasetWorkspaceId && !selectedDatasetVersionId) {
      setReadinessStatus('blocked');
      setReadinessReport(null);
      setReadinessError('工作空间必须先固化为版本，才能执行交付预检。');
      return undefined;
    }
    if (requiresLabelMap && Object.keys(parsedLabelMap).length === 0) {
      setReadinessStatus('idle');
      setReadinessReport(null);
      setReadinessError('');
      return undefined;
    }

    const timerId = window.setTimeout(async () => {
      setReadinessStatus('checking');
      setReadinessError('');
      try {
        const report = await requestReadiness();
        if (!cancelled) {
          setReadinessReport(report);
          setReadinessStatus(report.ready ? 'ready' : 'blocked');
        }
      } catch (error) {
        if (!cancelled) {
          setReadinessReport(null);
          setReadinessStatus('error');
          setReadinessError(error.message || '训练数据检查失败');
        }
      }
    }, 350);

    return () => {
      cancelled = true;
      window.clearTimeout(timerId);
    };
  }, [parsedLabelMap, requestReadiness, requiresLabelMap, selectedDatasetVersionId, selectedDatasetWorkspaceId]);

  const handleCheckReadiness = async () => {
    if (requiresLabelMap && selectedDatasetWorkspaceId && !selectedDatasetVersionId) {
      setReadinessStatus('blocked');
      setReadinessReport(null);
      setReadinessError('工作空间必须先固化为版本，才能执行交付预检。');
      return;
    }
    if (requiresLabelMap && Object.keys(parsedLabelMap).length === 0) {
      setReadinessStatus('idle');
      setReadinessReport(null);
      setReadinessError('请先配置至少一个有效类别');
      return;
    }
    setReadinessStatus('checking');
    setReadinessError('');
    try {
      const report = await requestReadiness();
      setReadinessReport(report);
      setReadinessStatus(report.ready ? 'ready' : 'blocked');
    } catch (error) {
      setReadinessReport(null);
      setReadinessStatus('error');
      setReadinessError(error.message || '训练数据检查失败');
    }
  };

  const handlePrepareTrainingHandoff = async (event) => {
    event.preventDefault();
    setHandoffChecking(true);
    try {
      if (requiresLabelMap && Object.keys(parsedLabelMap).length === 0) {
        throw new Error('类别映射不能为空，请至少添加一个有效类别。');
      }
      if (selectedDatasetWorkspaceId && !selectedDatasetVersionId) {
        throw new Error('请先将所选工作空间固化为数据集版本，再执行交付检查。');
      }
      const report = await requestReadiness();
      setReadinessReport(report);
      setReadinessStatus(report.ready ? 'ready' : 'blocked');
      setReadinessError('');
      if (!report.ready) {
        throw new Error(`训练数据尚未就绪：${report.blockers?.[0] || '请先补充有效标注数据'}`);
      }
      const target = report.dataset_version?.version_id || selectedDatasetVersionId || '当前标注库';
      showToast(`训练数据包可交付：${target}，请交由外部训练流程使用。`, 'success');
    } catch (error) {
      showToast(`训练数据包交付检查失败: ${error.message}`, 'error');
    } finally {
      setHandoffChecking(false);
    }
  };

  const handleFetchAutoLabels = async () => {
    try {
      const response = await apiService.getDatasetClasses(taskType);
      if (response.status === 'success' && response.classes?.length > 0) {
        setLabelMapRows(response.classes.map((name, index) => ({ name, id: index })));
        showToast(`已载入 ${response.classes.length} 个标注类别。`, 'success');
      } else {
        showToast('当前任务暂无已标注类别，请先完成标注。', 'warning');
      }
    } catch (error) {
      showToast(`读取标注类别失败: ${error.message}`, 'error');
    }
  };

  const handleTaskTypeChange = (taskValue) => {
    setTaskType(taskValue);
    setSelectedDatasetVersionId('');
    if (taskValue === 'generic') {
      setDatasetVersionExportFormat(GENERIC_TRAINING_PREPARATION_EXPORT_FORMAT);
    } else if (!selectedDatasetWorkspaceId) {
      setDatasetVersionExportFormat(DEFAULT_DATASET_VERSION_EXPORT_FORMAT);
    }
  };

  const handleDatasetWorkspaceChange = useCallback((workspaceId) => {
    setSelectedDatasetWorkspaceId(workspaceId);
    setSelectedDatasetVersionId('');
    setDatasetVersionExportFormat(workspaceId || taskType === GENERIC_TRAINING_PREPARATION_TASK
      ? GENERIC_TRAINING_PREPARATION_EXPORT_FORMAT
      : DEFAULT_DATASET_VERSION_EXPORT_FORMAT);
  }, [taskType]);

  const handleCreateDatasetVersionFromCurrentDataset = async () => {
    setCreatingDatasetVersion(true);
    setDatasetVersionsError('');
    try {
      const stamp = new Date().toISOString().slice(0, 19).replace(/[T:]/g, '-');
      const version = await apiService.createDatasetVersionFromCurrentDataset({
        name: `${taskType}-${datasetVersionExportFormat}-${stamp}`,
        description: `${selectedDatasetWorkspace?.name || '当前标注库'}的 ${taskType} 数据交付版本。`,
        exportFormat: datasetVersionExportFormat,
        workspaceId: selectedDatasetWorkspaceId
      });
      setDatasetVersions((current) => [
        version,
        ...current.filter((item) => item.version_id !== version.version_id)
      ]);
      setDatasetVersionsStatus('ready');
      setSelectedDatasetVersionId(version.version_id);
      showToast('当前标注库已固化为可追溯的数据集版本。', 'success');
    } catch (error) {
      const message = error.message || '当前标注库固化失败，请检查导出准备状态。';
      setDatasetVersionsError(message);
      showToast(`数据集版本创建失败: ${message}`, 'error');
    } finally {
      setCreatingDatasetVersion(false);
    }
  };

  const handleModelUpload = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setUploadProgress(0);
    try {
      await apiService.uploadModel(file, setUploadProgress);
      await loadModelsList();
      showToast(`预标注模型资产 ${file.name} 已导入。`, 'success');
    } catch (error) {
      showToast(`模型资产导入失败: ${error.message}`, 'error');
    } finally {
      setUploading(false);
      event.target.value = '';
    }
  };

  const updateLabelRow = (index, field, value) => {
    setLabelMapRows((rows) => rows.map((row, rowIndex) => (
      rowIndex === index ? { ...row, [field]: value } : row
    )));
  };
  useWorkflowTargetFocus('model', `${datasetVersionsStatus}-${readinessStatus}`);

  return (
    <div className="main-display-panel model-workspace-scroll training-preparation-workspace">
      <header className="training-preparation-header">
        <div>
          <span className="training-preparation-kicker">Training preparation</span>
          <h2>把标注数据整理成可交付版本</h2>
          <p>检查样本和类别映射，固化数据集版本，核对导出包与谱系。模型训练由外部流程接管。</p>
        </div>
        <div className="training-preparation-boundary">
          <PackageCheck size={18} aria-hidden="true" />
          <span>平台边界：数据准备与交付</span>
        </div>
      </header>

      <div className="training-preparation-layout">
        <form className="training-preparation-primary" onSubmit={handlePrepareTrainingHandoff}>
          <section className="training-preparation-section">
            <div className="training-preparation-section-head">
              <div>
                <span>数据任务</span>
                <h3>选择标注数据契约</h3>
              </div>
            </div>
            <div className="training-preparation-task-tabs" role="tablist" aria-label="训练准备任务类型">
              {TRAINING_PREP_TASKS.map((task) => (
                <button
                  key={task.value}
                  type="button"
                  role="tab"
                  aria-selected={taskType === task.value}
                  className={taskType === task.value ? 'is-active' : ''}
                  onClick={() => handleTaskTypeChange(task.value)}
                >
                  {task.trainingPrepLabel}
                </button>
              ))}
            </div>
            <p className="training-preparation-task-description">
              {selectedTaskConfig.trainingPrepDescription}
            </p>
          </section>

          {selectedTaskConfig.requiresLabelMap ? (
            <section className="training-preparation-section">
            <div className="training-preparation-section-head">
              <div>
                <span>类别映射</span>
                <h3>确认标签名称与 ID</h3>
              </div>
              <button type="button" className="training-preparation-text-button" onClick={handleFetchAutoLabels}>
                拉取已有标签
              </button>
            </div>

            <div className="training-preparation-label-table" role="group" aria-label="类别映射表">
              <div className="training-preparation-label-row is-header">
                <span>类别名称</span>
                <span>类别 ID</span>
                <span>操作</span>
              </div>
              {labelMapRows.map((row, index) => (
                <div className="training-preparation-label-row" key={`${index}-${row.name}`}>
                  <input
                    className="input-field"
                    value={row.name}
                    aria-label={`第 ${index + 1} 行类别名称`}
                    onChange={(event) => updateLabelRow(index, 'name', event.target.value)}
                  />
                  <input
                    className="input-field"
                    type="number"
                    min="0"
                    value={row.id}
                    aria-label={`第 ${index + 1} 行类别 ID`}
                    onChange={(event) => updateLabelRow(index, 'id', event.target.value)}
                  />
                  <button
                    type="button"
                    aria-label={`删除第 ${index + 1} 行类别`}
                    disabled={labelMapRows.length === 1}
                    onClick={() => setLabelMapRows((rows) => rows.filter((_, rowIndex) => rowIndex !== index))}
                  >
                    删除
                  </button>
                </div>
              ))}
            </div>

            <div className="training-preparation-label-actions">
              <button
                type="button"
                onClick={() => setLabelMapRows((rows) => [
                  ...rows,
                  { name: '', id: Math.max(-1, ...rows.map((row) => Number(row.id) || 0)) + 1 }
                ])}
              >
                添加类别
              </button>
              <button
                type="button"
                onClick={() => setLabelMapRows((rows) => rows.map((row, index) => ({ ...row, id: index })))}
              >
                重新编号
              </button>
            </div>
            </section>
          ) : (
            <section className="training-preparation-section training-preparation-generic-contract">
              <div className="training-preparation-section-head">
                <div>
                  <span>通用资产标注契约</span>
                  <h3>按资产与标注生成 Manifest</h3>
                </div>
              </div>
              <p>
                支持音频、文本、文档、点云、表格、图像和视频；每个资产只要保存至少一条结构化标注，
                就会进入可追溯的通用数据包预检。
              </p>
            </section>
          )}

          <section className={`model-readiness-panel is-${readinessStatus}`} data-workflow-section="readiness_report">
            <div className="model-readiness-header">
              <div>
                <span>交付预检</span>
                <strong>
                  {readinessStatus === 'checking' && '正在核对样本'}
                  {readinessStatus === 'ready' && '训练数据包可交付'}
                  {readinessStatus === 'blocked' && '训练数据尚未就绪'}
                  {readinessStatus === 'error' && '预检服务不可用'}
                  {readinessStatus === 'idle' && '等待有效类别映射'}
                </strong>
              </div>
              <button
                type="button"
                onClick={handleCheckReadiness}
                disabled={readinessStatus === 'checking'}
              >
                <RefreshCw size={14} aria-hidden="true" />
                重新检查
              </button>
            </div>

            {readinessReport && (
              <>
                <TrainingReadinessMetrics report={readinessReport} generic={isGenericTask} />
                {(readinessReport.blockers?.length > 0 || readinessReport.warnings?.length > 0) && (
                  <div className="model-readiness-messages">
                    {readinessReport.blockers?.map((message) => (
                      <span className="is-blocker" key={`blocker-${message}`}>
                        <AlertCircle size={14} aria-hidden="true" />{message}
                      </span>
                    ))}
                    {readinessReport.warnings?.map((message) => (
                      <span className="is-warning" key={`warning-${message}`}>
                        <AlertCircle size={14} aria-hidden="true" />{message}
                      </span>
                    ))}
                  </div>
                )}
              </>
            )}
            {readinessError && (
              <div className="model-readiness-messages">
                <span className="is-blocker"><AlertCircle size={14} aria-hidden="true" />{readinessError}</span>
              </div>
            )}
          </section>

          <button
            type="submit"
            className="training-preparation-submit"
            disabled={
              handoffChecking
              || readinessStatus === 'checking'
              || readinessStatus === 'error'
              || readinessStatus === 'idle'
              || readinessReport?.ready === false
              || (selectedDatasetWorkspaceId && !selectedDatasetVersionId)
            }
          >
            <CheckCircle2 size={17} aria-hidden="true" />
            {handoffChecking ? '正在核对交付条件' : '确认数据包可交付'}
          </button>
        </form>

        <aside className="training-preparation-side">
          <DatasetVersionRegistry
            datasetWorkspaces={datasetWorkspaces}
            datasetWorkspacesStatus={datasetWorkspacesStatus}
            datasetWorkspacesError={datasetWorkspacesError}
            selectedDatasetWorkspaceId={selectedDatasetWorkspaceId}
            onDatasetWorkspaceChange={handleDatasetWorkspaceChange}
            datasetVersions={datasetVersions}
            datasetVersionsStatus={datasetVersionsStatus}
            datasetVersionsError={datasetVersionsError}
            selectedDatasetVersion={selectedDatasetVersion}
            selectedDatasetVersionId={selectedDatasetVersionId}
            setSelectedDatasetVersionId={setSelectedDatasetVersionId}
            datasetVersionExportFormat={datasetVersionExportFormat}
            datasetVersionExportLocked={Boolean(
              selectedDatasetWorkspaceId || isGenericTask
            )}
            setDatasetVersionExportFormat={setDatasetVersionExportFormat}
            creatingDatasetVersion={creatingDatasetVersion}
            datasetVersionSummary={datasetVersionSummary}
            datasetVersionLineage={datasetVersionLineage}
            datasetVersionSummaryStatus={datasetVersionSummaryStatus}
            datasetVersionSummaryError={datasetVersionSummaryError}
            datasetVersionLineageError={datasetVersionLineageError}
            loadDatasetVersions={loadDatasetVersions}
            handleCreateDatasetVersionFromCurrentDataset={handleCreateDatasetVersionFromCurrentDataset}
          />

          <section className="training-preparation-handoff-note">
            <PackageCheck size={20} aria-hidden="true" />
            <div>
              <strong>交付清单</strong>
              <p>数据文件、标注、类别映射、导出格式、版本摘要和来源谱系全部就绪后，交由外部训练系统消费。</p>
            </div>
          </section>
        </aside>
      </div>

      <section className="prelabel-model-assets">
        <div className="training-preparation-section-head">
          <div>
            <span>辅助标注资源</span>
            <h3>预标注模型资产</h3>
          </div>
          <div className="prelabel-model-assets-actions">
            <button type="button" onClick={loadModelsList}>
              <RefreshCw size={14} aria-hidden="true" />刷新资产
            </button>
            <button type="button" onClick={() => fileInputRef.current?.click()} disabled={uploading}>
              <UploadCloud size={15} aria-hidden="true" />
              {uploading ? `导入中 ${uploadProgress}%` : '导入模型资产'}
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept=".onnx,.pth,.pt"
              onChange={handleModelUpload}
              hidden
            />
          </div>
        </div>
        <p className="prelabel-model-assets-copy">这些模型只用于预标注、推理和质量检查，不参与站内训练。</p>
        {modelsStatus === 'loading' && <p className="training-preparation-muted">正在加载模型资产...</p>}
        {modelsError && <p className="training-preparation-error">{modelsError}</p>}
        {modelsStatus === 'ready' && modelsList.length === 0 ? (
          <div className="prelabel-model-assets-empty">
            <Box size={20} aria-hidden="true" />
            <span>暂无模型资产，可以导入 ONNX、PTH 或 PT 文件供预标注使用。</span>
          </div>
        ) : (
          <div className="prelabel-model-assets-list">
            {modelsList.map((model) => (
              <article key={model.local_path || model.filename}>
                <div className="prelabel-model-assets-icon"><Box size={17} aria-hidden="true" /></div>
                <div>
                  <strong>{model.filename}</strong>
                  <span>{model.size_mb ?? 0} MB · {model.updated_at || '时间未知'}</span>
                </div>
                <span className="prelabel-model-assets-format">
                  {model.filename?.split('.').pop()?.toUpperCase() || 'MODEL'}
                </span>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
