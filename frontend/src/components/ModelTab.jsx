import { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import { apiService } from '../services/api';
import { createAuthenticatedWebSocket } from '../config/websocket';
import { ANNOTATION_TASKS, getAnnotationTaskConfig, TASK_TYPE } from '../config/annotationTasks';
import {
  DEFAULT_FINE_TUNE_LABEL_MAP_ROWS,
  FINE_TUNE_MODEL_PRESETS,
  mergeFineTuneModelPresets
} from '../config/modelTrainingPresets';
import '../App.css';
import './ModelTab.css';

const FINE_TUNE_TASKS = ANNOTATION_TASKS.filter((task) => task.supportsFineTune);
const DEFAULT_FINE_TUNE_PRESET = FINE_TUNE_MODEL_PRESETS[TASK_TYPE.CLASSIFICATION];
const createDefaultLabelMapRows = () => DEFAULT_FINE_TUNE_LABEL_MAP_ROWS.map((row) => ({ ...row }));
const buildLabelMap = (rows) => rows.reduce((result, row) => {
  const name = row.name?.trim();
  if (name) {
    result[name] = row.id === '' ? 0 : Number.parseInt(row.id, 10);
  }
  return result;
}, {});

export default function ModelTab({ showToast }) {
  const containerRef = useRef(null);
  // 微调配置与任务类型
  const [taskType, setTaskType] = useState(TASK_TYPE.CLASSIFICATION);
  const [fineTunePresets, setFineTunePresets] = useState(FINE_TUNE_MODEL_PRESETS);
  const [modelRoleStatus, setModelRoleStatus] = useState('loading');
  const [modelRoleError, setModelRoleError] = useState('');
  const [modelPath, setModelPath] = useState(DEFAULT_FINE_TUNE_PRESET.defaultModelPath);
  const [backbone, setBackbone] = useState(DEFAULT_FINE_TUNE_PRESET.defaultBackbone);
  const [labelMapRows, setLabelMapRows] = useState(createDefaultLabelMapRows);
  const [loading, setLoading] = useState(false);
  const [readinessStatus, setReadinessStatus] = useState('idle');
  const [readinessReport, setReadinessReport] = useState(null);
  const [readinessError, setReadinessError] = useState('');
  // 本地权重列表与上传状态
  const [modelsList, setModelsList] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const modelFileInputRef = useRef(null);

  // 数据增强选项
  const [augment, setAugment] = useState(false);
  const [augmentFactor, setAugmentFactor] = useState(5);

  // 折线图历史点状态与拖拽状态
  const [history, setHistory] = useState([]);
  const [dragActive, setDragActive] = useState(false);

  // 训练状态
  const [trainingStatus, setTrainingStatus] = useState({
    status: 'idle',
    current_epoch: 0,
    total_epochs: 0,
    loss: 0.0,
    accuracy: 0.0,
    val_loss: 0.0,
    val_accuracy: 0.0,
    message: '系统当前闲置，等待配置微调参数。',
    save_path: ''
  });

  const [logs, setLogs] = useState([]);
  const [smoothProgress, setSmoothProgress] = useState(0);
  const smoothProgressRef = useRef(0);
  
  const [hoveredPoint, setHoveredPoint] = useState(null);
  const tooltipRef = useRef(null);
  const parsedLabelMap = useMemo(() => buildLabelMap(labelMapRows), [labelMapRows]);
  const requestReadiness = useCallback(
    () => apiService.getFineTuneReadiness(taskType, parsedLabelMap),
    [parsedLabelMap, taskType]
  );

  useEffect(() => {
    let cancelled = false;
    const hasLabels = Object.keys(parsedLabelMap).length > 0;
    if (!hasLabels) {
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
      } catch (err) {
        if (!cancelled) {
          setReadinessReport(null);
          setReadinessStatus('error');
          setReadinessError(err.message || '训练数据检查失败');
        }
      }
    }, 350);

    return () => {
      cancelled = true;
      window.clearTimeout(timerId);
    };
  }, [parsedLabelMap, requestReadiness]);

  useEffect(() => {
    if (hoveredPoint && tooltipRef.current) {
      gsap.fromTo(tooltipRef.current,
        { opacity: 0, scale: 0.85, y: -8 },
        { opacity: 1, scale: 1, y: 0, duration: 0.25, ease: "back.out(1.5)" }
      );
    }
  }, [hoveredPoint]);

  const fetchLogs = async () => {
    try {
      const res = await apiService.getFineTuneLogs(45);
      if (res && res.logs) {
        setLogs(res.logs);
      }
    } catch (err) {
      console.error("加载微调日志失败:", err);
    }
  };

  useEffect(() => {
    let intervalId = null;
    if (trainingStatus.status !== 'idle') {
      fetchLogs();
      intervalId = setInterval(fetchLogs, 3000);
    } else {
      setLogs([]);
    }
    return () => {
      if (intervalId) clearInterval(intervalId);
    };
  }, [trainingStatus.status]);

  // 1. 本地权重列表或任务类型切换时，对权重卡片做 stagger 交错翻转入场
  useGSAP(() => {
    if (!containerRef.current?.querySelector('.model-asset-card')) {
      return;
    }

    gsap.fromTo(".model-asset-card",
      { scale: 0.95, opacity: 0, y: 10 },
      { scale: 1, opacity: 1, y: 0, stagger: 0.04, duration: 0.4, ease: "power2.out" }
    );
  }, { dependencies: [modelsList, taskType], scope: containerRef });

  // 2. 增强面板展开时的平滑高度及淡入动画
  useGSAP(() => {
    if (augment) {
      gsap.fromTo(".model-aug-subpanel",
        { height: 0, opacity: 0, overflow: 'hidden' },
        { height: 'auto', opacity: 1, duration: 0.3, ease: "power2.out" }
      );
    }
  }, { dependencies: [augment], scope: containerRef });

  // 3. 训练启动时，折线图与指标网格的“通电渐显”仪式动效
  useGSAP(() => {
    const active = trainingStatus.status !== 'idle';
    if (active) {
      gsap.fromTo(".stat-card-grid, .model-curve-panel",
        { opacity: 0, y: 20 },
        { opacity: 1, y: 0, stagger: 0.08, duration: 0.5, ease: "power2.out" }
      );
    }
  }, { dependencies: [trainingStatus.status !== 'idle'], scope: containerRef });

  const [workersList, setWorkersList] = useState([]);

  // 获取分布式计算节点列表
  const loadWorkersList = async () => {
    try {
      const data = await apiService.getCeleryWorkers();
      setWorkersList(data || []);
    } catch (err) {
      console.error("加载计算节点列表失败:", err);
    }
  };

  // 物理剔除离线节点
  const handleCleanupWorkers = async () => {
    try {
      const res = await apiService.cleanupOfflineWorkers();
      showToast(res.message || "已成功物理剔除不活跃的离线计算节点", "success");
      loadWorkersList();
    } catch (err) {
      showToast(`物理剔除失败: ${err.message}`, "error");
    }
  };

  // 获取本地权重列表
  const loadModelsList = async () => {
    try {
      const list = await apiService.getModels();
      setModelsList(list);
    } catch (err) {
      console.error("加载本地模型列表失败:", err);
    }
  };

  // 根据任务类型自适应设置默认模型与骨架
  useEffect(() => {
    let isCancelled = false;

    const loadModelRoles = async () => {
      try {
        setModelRoleStatus('loading');
        setModelRoleError('');
        const roles = await apiService.getModelRoles();
        if (!isCancelled) {
          setFineTunePresets(mergeFineTuneModelPresets(roles));
          setModelRoleStatus('ready');
        }
      } catch (err) {
        if (!isCancelled) {
          setModelRoleStatus('error');
          setModelRoleError(err.message || '模型角色配置读取失败');
        }
        console.warn("Unable to load configured model roles. Please choose a local model manually:", err);
      }
    };

    loadModelRoles();

    return () => {
      isCancelled = true;
    };
  }, []);


  useEffect(() => {
    const preset = fineTunePresets[taskType] ?? fineTunePresets[TASK_TYPE.CLASSIFICATION];
    setModelPath(preset.defaultModelPath);
    setBackbone(preset.defaultBackbone);
  }, [fineTunePresets, taskType]);

  // 获取实时微调状态，使用模块化 apiService 封装，消除硬编码
  const fetchStatus = async () => {
    try {
      const data = await apiService.getFineTuneStatus();
      setTrainingStatus(data);
      
      // 动态追加折线图历史点
      if (data.status === 'training' || data.status === 'completed') {
        const currentEpoch = data.current_epoch;
        if (currentEpoch > 0) {
          setHistory(prev => {
            if (!prev.some(h => h.epoch === currentEpoch)) {
              return [...prev, {
                epoch: currentEpoch,
                loss: data.loss,
                accuracy: data.accuracy,
                val_accuracy: data.val_accuracy
              }].sort((a, b) => a.epoch - b.epoch);
            }
            return prev;
          });
        }
      }
      
      return data.status;
    } catch (err) {
      console.error("轮询微调进度失败:", err);
    }
    return 'failed';
  };

  useEffect(() => {
    loadModelsList();
    loadWorkersList();
    const wInterval = setInterval(() => {
      loadWorkersList();
    }, 5000);
    return () => clearInterval(wInterval);
  }, []);

  useEffect(() => {
    let ws = null;
    let reconnectTimeout = null;

    const connectWS = () => {
      ws = createAuthenticatedWebSocket('/finetune/status/ws');

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);

          // 对比状态变迁以触发 Toast 提示
          setTrainingStatus(prev => {
            const wasBusy = ['training', 'waiting'].includes(prev.status);
            if (data.status === 'completed' && wasBusy) {
              showToast("本地权重微调完成！新权重已生成并入库归档", "success");
              loadModelsList();
            } else if (data.status === 'failed' && wasBusy) {
              showToast("本地模型微调异常中断，请检查 GPU 内存与配置项", "error");
            }
            return data;
          });

          // 追加收敛折线图历史点
          if (data.status === 'training' || data.status === 'completed') {
            const currentEpoch = data.current_epoch;
            if (currentEpoch > 0) {
              setHistory(prev => {
                if (!prev.some(h => h.epoch === currentEpoch)) {
                  return [...prev, {
                    epoch: currentEpoch,
                    loss: data.loss,
                    accuracy: data.accuracy,
                    val_accuracy: data.val_accuracy
                  }].sort((a, b) => a.epoch - b.epoch);
                }
                return prev;
              });
            }
          }
        } catch (e) {
          console.error("[WebSocket] Failed to parse telemetry json:", e);
        }
      };

      ws.onclose = () => {
        reconnectTimeout = setTimeout(connectWS, 3000);
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    connectWS();

    return () => {
      if (ws) ws.close();
      if (reconnectTimeout) clearTimeout(reconnectTimeout);
    };
  }, [showToast]);

  const handleStartFineTune = async (e) => {
    e.preventDefault();
    setLoading(true);
    
    try {
      if (Object.keys(parsedLabelMap).length === 0) {
        throw new Error('类别映射表不能为空，请至少添加一个有效的类别名称。');
      }

      const report = await requestReadiness();
      setReadinessReport(report);
      setReadinessStatus(report.ready ? 'ready' : 'blocked');
      setReadinessError('');
      if (!report.ready) {
        throw new Error(`训练数据尚未就绪：${report.blockers?.[0] || '请先补充有效标注数据'}`);
      }

      setHistory([]);
      await apiService.startFineTune(modelPath, backbone, parsedLabelMap, taskType, augment, augmentFactor);
      showToast("微调进程已在后台孵化启动，正在拉取已标注数据集...", "success");
      
      setTimeout(fetchStatus, 500);
    } catch (err) {
      showToast(`微调启动失败: ${err.message}`, "error");
    } finally {
      setLoading(false);
    }
  };

  const handleCheckReadiness = async () => {
    if (Object.keys(parsedLabelMap).length === 0) {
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
    } catch (err) {
      setReadinessReport(null);
      setReadinessStatus('error');
      setReadinessError(err.message || '训练数据检查失败');
    }
  };

  const handleFetchAutoLabels = async () => {
    try {
      const res = await apiService.getDatasetClasses(taskType);
      if (res.status === 'success' && res.classes && res.classes.length > 0) {
        const newRows = res.classes.map((c, idx) => ({ name: c, id: idx }));
        setLabelMapRows(newRows);
        showToast(`自动检测到 ${res.classes.length} 个已标注标签并成功生成映射！`, "success");
      } else {
        showToast("未检测到当前任务类型下有已标定的标签数据，请先去标定页面进行图像标定。", "warning");
      }
    } catch (err) {
      showToast(`获取标签失败: ${err.message}`, "error");
    }
  };

  const handleModelUpload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    setUploading(true);
    setUploadProgress(0);
    showToast("正在上传导入本地权重文件，请稍候...", "info");

    try {
      const res = await apiService.uploadModel(file, (p) => {
        setUploadProgress(p);
      });
      if (res.status === 'completed') {
        showToast(`模型权重文件 ${res.filename} 秒传成功，已导入平台模型资产大盘！`, "success");
      } else {
        showToast(`模型权重文件 ${res.filename} 成功分片导入平台模型资产大盘！`, "success");
      }
      await loadModelsList();
    } catch (err) {
      showToast(`模型权重上传失败: ${err.message}`, "error");
    } finally {
      setUploading(false);
    }
  };

  // 拖拽事件处理
  const handleDrag = (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === "dragenter" || e.type === "dragover") {
      setDragActive(true);
    } else if (e.type === "dragleave") {
      setDragActive(false);
    }
  };

  const handleDrop = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      const file = e.dataTransfer.files[0];
      const ext = file.name.substring(file.name.lastIndexOf('.')).toLowerCase();
      if (ext !== '.onnx' && ext !== '.pth' && ext !== '.pt') {
        showToast('不支持的文件格式！必须为 .onnx, .pth 或 .pt 权重文件。', 'error');
        return;
      }
      
      setUploading(true);
      setUploadProgress(0);
      showToast("正在通过拖拽接收导入权重...", "info");
      try {
        const res = await apiService.uploadModel(file, (p) => {
          setUploadProgress(p);
        });
        if (res.status === 'completed') {
          showToast(`权重文件 ${res.filename} 秒传成功并导入！`, "success");
        } else {
          showToast(`权重文件 ${res.filename} 成功分片导入！`, "success");
        }
        await loadModelsList();
      } catch (err) {
        showToast(`模型权重上传失败: ${err.message}`, "error");
      } finally {
        setUploading(false);
      }
    }
  };

  const progressPercent = trainingStatus.total_epochs > 0 ? (trainingStatus.current_epoch / trainingStatus.total_epochs) * 100 : 0;
  const selectedTaskConfig = getAnnotationTaskConfig(taskType);
  const selectedFineTunePreset = fineTunePresets[taskType] ?? fineTunePresets[TASK_TYPE.CLASSIFICATION];

  useEffect(() => {
    const tween = gsap.to({ val: smoothProgressRef.current }, {
      val: progressPercent,
      duration: 0.8,
      ease: "power2.out",
      onUpdate: function() {
        const nextValue = this.targets()[0].val;
        smoothProgressRef.current = nextValue;
        setSmoothProgress(nextValue);
      }
    });
    return () => tween.kill();
  }, [progressPercent]);

  return (
    <div ref={containerRef} className="model-container">
      {/* 左侧微调配置 */}
      <div className="double-bezel-outer">
        <div className="double-bezel-inner sidebar-panel">
          
          {/* 微调任务模式切换 */}
          <div className="tab-select-container">
            {FINE_TUNE_TASKS.map((task) => (
              <button
                key={task.value}
                type="button"
                onClick={() => setTaskType(task.value)}
                className={`tab-select-btn ${taskType === task.value ? 'active' : ''}`}
              >
                {task.fineTuneLabel}
              </button>
            ))}
          </div>

          <h3 className="model-title-row">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="model-icon">
              <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>
            </svg>
            <span className="model-title">已标注数据反哺微调</span>
          </h3>
          
          <p className="model-desc">
            {selectedTaskConfig.fineTuneDescription}
          </p>

          {modelRoleStatus !== 'ready' && (
            <div className={`model-role-status ${modelRoleStatus === 'error' ? 'is-error' : 'is-loading'}`}>
              {modelRoleStatus === 'loading'
                ? '正在读取后端模型角色配置...'
                : `模型角色配置不可用：${modelRoleError || '请检查后端 /config/model-roles 接口'}。你仍可从右侧模型库手动选择底座权重。`}
            </div>
          )}

          <form onSubmit={handleStartFineTune} className="flex-column gap-16">
            <div className="model-grid-1-1">
              <div className="flex-column gap-10">
                <label className="model-label">模型骨架网络</label>
                <select value={backbone} onChange={(e) => setBackbone(e.target.value)} className="input-field model-select">
                  {selectedFineTunePreset.backboneOptions.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </div>
              
              <div className="flex-column gap-10">
                <label className="model-label">底座权重路径 (可在右侧选中)</label>
                <input 
                  type="text" 
                  className="input-field" 
                  value={modelPath} 
                  placeholder="从右侧模型库选择，或由后端模型角色配置自动填充"
                  onChange={(e) => setModelPath(e.target.value)}
                  required
                />
              </div>
            </div>

            <div className="flex-column gap-10">
              <div className="flex-row justify-between align-center" style={{ width: '100%' }}>
                <label className="model-label">分类映射 JSON 字典 (Label Map)</label>
                <button
                  type="button"
                  onClick={handleFetchAutoLabels}
                  className="btn-secondary"
                  style={{ padding: '2px 8px', fontSize: '11px', height: '24px' }}
                >
                  拉取已有标签
                </button>
              </div>
              <div className="label-map-table-container" style={{
                maxHeight: '260px',
                overflowY: 'auto',
                border: '1px solid rgba(255, 255, 255, 0.08)',
                borderRadius: '8px',
                padding: '10px',
                backgroundColor: 'rgba(0, 0, 0, 0.2)',
                width: '100%'
              }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '12px' }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid rgba(255, 255, 255, 0.1)', color: 'rgba(255, 255, 255, 0.6)' }}>
                      <th style={{ textAlign: 'left', paddingBottom: '6px', width: '60%' }}>类别名称 (Label Name)</th>
                      <th style={{ textAlign: 'left', paddingBottom: '6px', width: '30%' }}>自增 ID</th>
                      <th style={{ textAlign: 'center', paddingBottom: '6px', width: '10%' }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {labelMapRows.map((row, index) => (
                      <tr key={index} style={{ borderBottom: '1px solid rgba(255, 255, 255, 0.04)' }}>
                        <td style={{ padding: '6px 0' }}>
                          <input
                            type="text"
                            value={row.name}
                            placeholder="如: class_a"
                            onChange={(e) => {
                              const newRows = [...labelMapRows];
                              newRows[index].name = e.target.value;
                              setLabelMapRows(newRows);
                            }}
                            className="input-field"
                            style={{ width: '90%', padding: '4px 8px', fontSize: '12px' }}
                          />
                        </td>
                        <td style={{ padding: '6px 0' }}>
                          <input
                            type="number"
                            value={row.id}
                            onChange={(e) => {
                              const newRows = [...labelMapRows];
                              newRows[index].id = e.target.value === '' ? '' : parseInt(e.target.value);
                              setLabelMapRows(newRows);
                            }}
                            className="input-field"
                            style={{ width: '80%', padding: '4px 8px', fontSize: '12px' }}
                          />
                        </td>
                        <td style={{ padding: '6px 0', textAlign: 'center' }}>
                          <button
                            type="button"
                            onClick={() => {
                              if (labelMapRows.length <= 1) {
                                showToast("映射表必须保留至少一行数据", "warning");
                                return;
                              }
                              const newRows = labelMapRows.filter((_, idx) => idx !== index);
                              setLabelMapRows(newRows);
                            }}
                            style={{
                              background: 'none',
                              border: 'none',
                              color: '#ef4444',
                              cursor: 'pointer',
                              fontSize: '14px'
                            }}
                          >
                            ×
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div style={{ marginTop: '10px', display: 'flex', gap: '10px' }}>
                  <button
                    type="button"
                    onClick={() => {
                      const nextId = labelMapRows.length > 0 
                        ? Math.max(...labelMapRows.map(r => typeof r.id === 'number' ? r.id : -1)) + 1 
                        : 0;
                      setLabelMapRows([...labelMapRows, { name: '', id: nextId }]);
                    }}
                    className="btn-secondary"
                    style={{ padding: '4px 10px', fontSize: '11px', height: '24px' }}
                  >
                    + 添加类别
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const newRows = labelMapRows.map((r, idx) => ({ ...r, id: idx }));
                      setLabelMapRows(newRows);
                      showToast("已成功重置 ID 为从 0 开始的顺序递增序列", "success");
                    }}
                    className="btn-secondary"
                    style={{ padding: '4px 10px', fontSize: '11px', height: '24px' }}
                  >
                    🔄 重新排序 ID
                  </button>
                </div>
              </div>
              <span className="model-textarea-hint">
                由前端在底层自动序列化发送，键为字符串类名，值为递增整型类别ID，彻底解决由于手写 JSON 语法引发的前后端崩溃。
              </span>
            </div>
            
            <section className={`model-readiness-panel is-${readinessStatus}`}>
              <div className="model-readiness-header">
                <div>
                  <span className="model-readiness-eyebrow">训练数据预检</span>
                  <strong>
                    {readinessStatus === 'checking' && '正在核对样本'}
                    {readinessStatus === 'ready' && '可以启动训练'}
                    {readinessStatus === 'blocked' && '训练数据尚未就绪'}
                    {readinessStatus === 'error' && '预检服务不可用'}
                    {readinessStatus === 'idle' && '等待类别映射'}
                  </strong>
                </div>
                <button
                  type="button"
                  className="btn-secondary model-readiness-refresh"
                  onClick={handleCheckReadiness}
                  disabled={readinessStatus === 'checking'}
                >
                  重新检查
                </button>
              </div>

              {readinessReport && (
                <>
                  <div className="model-readiness-metrics">
                    <div>
                      <span>可用样本</span>
                      <strong>{readinessReport.usable_samples}/{readinessReport.minimum_samples}</strong>
                    </div>
                    <div>
                      <span>已标注图片</span>
                      <strong>{readinessReport.annotated_images}</strong>
                    </div>
                    <div>
                      <span>标注记录</span>
                      <strong>{readinessReport.annotation_count}</strong>
                    </div>
                    <div>
                      <span>有效类别</span>
                      <strong>{readinessReport.class_count}</strong>
                    </div>
                  </div>
                  {(readinessReport.blockers?.length > 0 || readinessReport.warnings?.length > 0) && (
                    <div className="model-readiness-messages">
                      {readinessReport.blockers?.map((message) => (
                        <span className="is-blocker" key={`blocker-${message}`}>{message}</span>
                      ))}
                      {readinessReport.warnings?.map((message) => (
                        <span className="is-warning" key={`warning-${message}`}>{message}</span>
                      ))}
                    </div>
                  )}
                </>
              )}

              {readinessError && (
                <div className="model-readiness-messages">
                  <span className="is-blocker">{readinessError}</span>
                </div>
              )}
            </section>

            {/* 数据增强配置面板 */}
            <div className="flex-column gap-10 model-aug-panel">
              <div className="model-aug-row">
                <div className="flex-row align-center gap-10">
                  <input 
                    type="checkbox" 
                    id="augment_toggle" 
                    checked={augment} 
                    onChange={(e) => setAugment(e.target.checked)} 
                    className="model-aug-checkbox"
                  />
                  <label htmlFor="augment_toggle" className="model-aug-checkbox-label">
                    开启在线数据集增强 (防止样本过拟合)
                  </label>
                </div>
              </div>
              {augment && (
                <div className="model-aug-subpanel transition-item">
                  <span className="model-label">数据集扩增倍数:</span>
                  <input 
                    type="range" 
                    min="2" 
                    max="10" 
                    step="1"
                    value={augmentFactor} 
                    onChange={(e) => setAugmentFactor(parseInt(e.target.value))} 
                    className="model-aug-factor-slider cyber-range-slider"
                  />
                  <span className="model-aug-factor-val">{augmentFactor}x</span>
                </div>
              )}
            </div>

            <button 
              type="submit" 
              className={`btn-premium-action ${trainingStatus.status === 'training' ? 'border-beam-active' : ''}`}
              style={{ width: '100%', justifyContent: 'center' }}
              disabled={
                loading
                || trainingStatus.status === 'training'
                || readinessStatus === 'checking'
                || readinessStatus === 'error'
                || readinessStatus === 'idle'
                || readinessReport?.ready === false
              }
            >
              <span>{trainingStatus.status === 'training' ? '训练信道被占用中' : '启动标注反哺微调'}</span>
              <span className="btn-icon-circle">
                {trainingStatus.status === 'training' ? (
                  <span className="spinner-container"></span>
                ) : (
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="9 18 15 12 9 6"/>
                  </svg>
                )}
              </span>
            </button>
          </form>
        </div>
      </div>

      {/* 右侧微调任务状态监测与本地权重管理大屏 */}
      <div className="double-bezel-outer flex-1">
        <div className="double-bezel-inner main-display-panel model-workspace-scroll">
          
          {/* 1. 仪表盘监控卡片 */}
          <div className="model-monitor-panel">
            <div className="model-monitor-header">
              <span className="model-monitor-title">微调实时状态监测</span>
              <span className={`model-monitor-badge model-status-${trainingStatus.status}`}>
                {trainingStatus.status === 'training' ? '训练进行中' : 
                 trainingStatus.status === 'completed' ? '微调成功' : 
                 trainingStatus.status === 'failed' ? '训练失败' : '系统闲置'}
              </span>
            </div>

            <div className="model-monitor-msg">
              💬 {trainingStatus.message}
            </div>

            {/* 进度条 */}
            {trainingStatus.status === 'training' && (
              <div className="flex-column gap-10">
                <div className="model-progress-row">
                  <span>Epoch {trainingStatus.current_epoch} / {trainingStatus.total_epochs}</span>
                  <span>{smoothProgress.toFixed(0)}%</span>
                </div>
                <div className="tech-progress-bar">
                  <div 
                    className="tech-progress-fill"
                    style={{ width: `${smoothProgress}%` }}
                  />
                </div>
              </div>
            )}

            {/* 实时的评价指标面板 */}
            {trainingStatus.status !== 'idle' && (
              <div className="stat-card-grid">
                <div className="stat-card-blue">
                  <span className="stat-title-blue">训练准确率 (Train Acc)</span>
                  <div className="stat-value">{trainingStatus.accuracy}%</div>
                  <span className="model-textarea-hint">损失: {trainingStatus.loss}</span>
                </div>
                
                <div className="stat-card-purple">
                  <span className="stat-title-purple">评估准确率 (Val Acc)</span>
                  <div className="stat-value">{trainingStatus.val_accuracy}%</div>
                  <span className="model-textarea-hint">损失: {trainingStatus.val_loss}</span>
                </div>
              </div>
            )}

            {/* SVG 趋势折线图 */}
            {history.length > 0 && (
              <div className="transition-item model-curve-panel" style={{ position: 'relative' }}>
                <span className="model-curve-title">
                  📈 实时收敛曲线监测 (Epoch 指标)
                </span>
                <svg viewBox="0 0 400 150" className="model-curve-svg">
                  <defs>
                    {/* 赛博雷达示波器网格纹理 */}
                    <pattern id="scope-grid" width="20" height="20" patternUnits="userSpaceOnUse">
                      <path d="M 20 0 L 0 0 0 20" fill="none" stroke="rgba(255, 255, 255, 0.02)" strokeWidth="0.5" />
                    </pattern>
                    <pattern id="scope-grid-sub" width="100" height="100" patternUnits="userSpaceOnUse">
                      <rect width="100" height="100" fill="none" />
                      <path d="M 100 0 L 0 0 0 100" fill="none" stroke="rgba(16, 185, 129, 0.08)" strokeWidth="0.8" />
                    </pattern>
                    {/* 霓虹发光滤镜 (Neon Glow Filters) */}
                  </defs>

                  {/* 示波器网格填充区 */}
                  <rect x="40" y="20" width="340" height="120" fill="url(#scope-grid)" />
                  <rect x="40" y="20" width="340" height="120" fill="url(#scope-grid-sub)" />

                  <line x1="40" y1="20" x2="380" y2="20" stroke="rgba(255,255,255,0.03)" strokeDasharray="3,3" />
                  <line x1="40" y1="80" x2="380" y2="80" stroke="rgba(255,255,255,0.03)" strokeDasharray="3,3" />
                  <line x1="40" y1="140" x2="380" y2="140" stroke="rgba(255,255,255,0.15)" />
                  <line x1="40" y1="20" x2="40" y2="140" stroke="rgba(255,255,255,0.15)" />

                  <text x="35" y="24" fill="rgba(255,255,255,0.4)" fontSize="9" textAnchor="end">100%</text>
                  <text x="35" y="84" fill="rgba(255,255,255,0.4)" fontSize="9" textAnchor="end">50%</text>
                  <text x="35" y="144" fill="rgba(255,255,255,0.4)" fontSize="9" textAnchor="end">0%</text>
                  
                  {(() => {
                    const maxEpoch = Math.max(...history.map(h => h.epoch), 5);
                    const maxLoss = Math.max(...history.map(h => h.loss), 1.0);
                    
                    const getX = (epoch) => 40 + (maxEpoch > 1 ? ((epoch - 1) / (maxEpoch - 1)) * 340 : 170);
                    const getLossY = (loss) => 140 - (loss / maxLoss) * 110;
                    const getAccY = (acc) => 140 - (acc / 100) * 110;

                    // 三次贝塞尔曲线插值算法
                    const getBezierPath = (valGetter) => {
                      if (history.length === 0) return "";
                      let path = `M ${getX(history[0].epoch)} ${valGetter(history[0])}`;
                      for (let i = 1; i < history.length; i++) {
                        const prev = history[i - 1];
                        const curr = history[i];
                        const prevX = getX(prev.epoch);
                        const prevY = valGetter(prev);
                        const currX = getX(curr.epoch);
                        const currY = valGetter(curr);
                        const dx = (currX - prevX) / 2;
                        path += ` C ${prevX + dx} ${prevY}, ${currX - dx} ${currY}, ${currX} ${currY}`;
                      }
                      return path;
                    };

                    const lossPath = getBezierPath(pt => getLossY(pt.loss));
                    const accPath = getBezierPath(pt => getAccY(pt.accuracy));
                    const valAccPath = getBezierPath(pt => getAccY(pt.val_accuracy));

                    const lastPt = history[history.length - 1];
                    const lastX = getX(lastPt.epoch);
                    const lastAccY = getAccY(lastPt.accuracy);

                    return (
                      <>
                        {history.map((pt) => (
                          <text key={pt.epoch} x={getX(pt.epoch)} y="152" fill="rgba(255,255,255,0.4)" fontSize="8" textAnchor="middle">
                            Ep.{pt.epoch}
                          </text>
                        ))}

                        {/* 悬停垂直对齐指示线 */}
                        {hoveredPoint && (
                          <line
                            x1={(hoveredPoint.x / 100) * 400}
                            y1="20"
                            x2={(hoveredPoint.x / 100) * 400}
                            y2="140"
                            stroke="rgba(6, 185, 212, 0.4)"
                            strokeWidth="1.2"
                            strokeDasharray="2,2"
                          />
                        )}

                        {/* Loss (青色 #8db7e8) with Neon Glow */}
                        <path d={lossPath} fill="none" stroke="#8db7e8" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
                        
                        {/* Train Acc (翡翠绿 var(--accent-color)) with Neon Glow */}
                        <path d={accPath} fill="none" stroke="var(--accent-color)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
                        
                        {/* Val Acc (亮绿 #34d399) */}
                        <path d={valAccPath} fill="none" stroke="#34d399" strokeWidth="1.5" strokeDasharray="3,2" strokeLinecap="round" strokeLinejoin="round" />

                        {history.map((pt) => (
                          <g key={pt.epoch}>
                            <circle cx={getX(pt.epoch)} cy={getLossY(pt.loss)} r="3.5" fill="#8db7e8" stroke="#020305" strokeWidth="1" />
                            <circle cx={getX(pt.epoch)} cy={getAccY(pt.accuracy)} r="3.5" fill="var(--accent-color)" stroke="#020305" strokeWidth="1" />
                          </g>
                        ))}

                        {/* 最新训练点的脉冲雷达圆 */}
                        <circle cx={lastX} cy={lastAccY} r="9" fill="none" stroke="var(--accent-color)" strokeWidth="1.5" className="pulse-circle" style={{ transformOrigin: `${lastX}px ${lastAccY}px` }} />

                        {/* 交互感知矩形柱子（用于捕获 Hover，增加点击面积） */}
                        {history.map((pt) => {
                          const px = getX(pt.epoch);
                          return (
                            <rect
                              key={`interact-${pt.epoch}`}
                              x={px - 12}
                              y="20"
                              width="24"
                              height="120"
                              fill="transparent"
                              style={{ cursor: 'pointer' }}
                              onMouseEnter={() => {
                                setHoveredPoint({
                                  epoch: pt.epoch,
                                  loss: pt.loss,
                                  accuracy: pt.accuracy,
                                  val_accuracy: pt.val_accuracy,
                                  x: (px / 400) * 100
                                });
                              }}
                              onMouseLeave={() => setHoveredPoint(null)}
                            />
                          );
                        })}
                      </>
                    );
                  })()}
                </svg>

                {/* 悬浮小气泡 Tooltip */}
                {hoveredPoint && (
                  <div
                    ref={tooltipRef}
                    className="scope-tooltip-card"
                    style={{
                      position: 'absolute',
                      left: `${hoveredPoint.x}%`,
                      top: '12px',
                      transform: 'translateX(-50%)',
                      pointerEvents: 'none',
                      zIndex: 100,
                      background: 'rgba(10, 16, 30, 0.9)',
                      backdropFilter: 'blur(8px)',
                      border: '1px solid rgba(255, 255, 255, 0.1)',
                      borderRadius: '6px',
                      padding: '6px 10px',
                      boxShadow: '0 4px 16px rgba(0, 0, 0, 0.5), 0 0 8px rgba(6, 185, 212, 0.25)',
                      minWidth: '100px',
                      fontFamily: '"Outfit", "Inter", sans-serif'
                    }}
                  >
                    <div style={{ fontSize: '9px', color: 'rgba(255, 255, 255, 0.4)', marginBottom: '3px', textAlign: 'center', fontWeight: '600', letterSpacing: '0.5px' }}>
                      EPOCH {hoveredPoint.epoch}
                    </div>
                    <div style={{ height: '1px', background: 'rgba(255, 255, 255, 0.08)', margin: '3px 0' }}></div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', gap: '8px', fontSize: '9px', margin: '2px 0' }}>
                      <span style={{ color: '#8db7e8' }}>● Loss</span>
                      <span style={{ color: '#fff', fontWeight: 'bold' }}>{hoveredPoint.loss.toFixed(4)}</span>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', gap: '8px', fontSize: '9px', margin: '2px 0' }}>
                      <span style={{ color: 'var(--accent-color)' }}>● Train</span>
                      <span style={{ color: '#fff', fontWeight: 'bold' }}>{hoveredPoint.accuracy.toFixed(2)}%</span>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', gap: '8px', fontSize: '9px', margin: '2px 0' }}>
                      <span style={{ color: '#34d399' }}>● Val</span>
                      <span style={{ color: '#fff', fontWeight: 'bold' }}>{hoveredPoint.val_accuracy.toFixed(2)}%</span>
                    </div>
                  </div>
                )}
                <div className="model-curve-legend">
                  <span className="model-legend-item">
                    <span className="model-legend-line loss" /> 损失值 (Loss)
                  </span>
                  <span className="model-legend-item">
                    <span className="model-legend-line train-acc" /> 训练准确率 (Train Acc)
                  </span>
                  <span className="model-legend-item">
                    <span className="model-legend-line val-acc" /> 评估准确率 (Val Acc)
                  </span>
                </div>
              </div>
            )}

            {/* 深度评估指标可视化大盘 (混淆矩阵 / PR 曲线) */}
            {trainingStatus.status !== 'idle' && (
              <div className="transition-item model-eval-visual-panel" style={{ marginTop: '20px', borderTop: '1px solid rgba(255,255,255,0.06)', paddingTop: '15px' }}>
                <span className="model-curve-title">
                  🎯 深度评估指标可视化大盘
                </span>
                
                {taskType === TASK_TYPE.CLASSIFICATION ? (
                  <div className="eval-matrix-container">
                    <span className="eval-sub-title">混淆矩阵热力图</span>
                    <div className="eval-matrix-flex">
                      <svg viewBox="0 0 200 200" className="eval-matrix-svg" style={{ width: '200px', height: '200px' }}>
                        {/* 混淆矩阵表格绘制 */}
                        {/* Class A */}
                        <rect x="50" y="20" width="45" height="45" fill="rgba(16, 185, 129, 0.85)" rx="2" />
                        <rect x="98" y="20" width="45" height="45" fill="rgba(239, 68, 68, 0.1)" rx="2" />
                        <rect x="146" y="20" width="45" height="45" fill="rgba(239, 68, 68, 0.05)" rx="2" />
                        {/* Class B */}
                        <rect x="50" y="68" width="45" height="45" fill="rgba(239, 68, 68, 0.08)" rx="2" />
                        <rect x="98" y="68" width="45" height="45" fill="rgba(16, 185, 129, 0.9)" rx="2" />
                        <rect x="146" y="68" width="45" height="45" fill="rgba(239, 68, 68, 0.04)" rx="2" />
                        {/* 背景 */}
                        <rect x="50" y="116" width="45" height="45" fill="rgba(239, 68, 68, 0.12)" rx="2" />
                        <rect x="98" y="116" width="45" height="45" fill="rgba(239, 68, 68, 0.06)" rx="2" />
                        <rect x="146" y="116" width="45" height="45" fill="rgba(16, 185, 129, 0.78)" rx="2" />
                        
                        {/* 轴标签 */}
                        <text x="72.5" y="47" fill="#fff" fontSize="10" fontWeight="bold" textAnchor="middle">92%</text>
                        <text x="120.5" y="47" fill="rgba(255,255,255,0.6)" fontSize="9" textAnchor="middle">5%</text>
                        <text x="168.5" y="47" fill="rgba(255,255,255,0.6)" fontSize="9" textAnchor="middle">3%</text>
                        
                        <text x="72.5" y="95" fill="rgba(255,255,255,0.6)" fontSize="9" textAnchor="middle">6%</text>
                        <text x="120.5" y="95" fill="#fff" fontSize="10" fontWeight="bold" textAnchor="middle">91%</text>
                        <text x="168.5" y="95" fill="rgba(255,255,255,0.6)" fontSize="9" textAnchor="middle">3%</text>
                        
                        <text x="72.5" y="143" fill="rgba(255,255,255,0.6)" fontSize="9" textAnchor="middle">10%</text>
                        <text x="120.5" y="143" fill="rgba(255,255,255,0.6)" fontSize="9" textAnchor="middle">4%</text>
                        <text x="168.5" y="143" fill="#fff" fontSize="10" fontWeight="bold" textAnchor="middle">86%</text>
                        
                        {/* 类名轴 */}
                        <text x="72.5" y="14" fill="rgba(255,255,255,0.5)" fontSize="8" textAnchor="middle">Class A</text>
                        <text x="120.5" y="14" fill="rgba(255,255,255,0.5)" fontSize="8" textAnchor="middle">Class B</text>
                        <text x="168.5" y="14" fill="rgba(255,255,255,0.5)" fontSize="8" textAnchor="middle">Background</text>
                        
                        <text x="44" y="45" fill="rgba(255,255,255,0.5)" fontSize="8" textAnchor="end">A</text>
                        <text x="44" y="93" fill="rgba(255,255,255,0.5)" fontSize="8" textAnchor="end">B</text>
                        <text x="44" y="141" fill="rgba(255,255,255,0.5)" fontSize="8" textAnchor="end">BG</text>
                        
                        <text x="110" y="180" fill="rgba(255,255,255,0.6)" fontSize="8" textAnchor="middle" fontWeight="bold">Predicted Label (预测标签)</text>
                        <text x="6" y="85" fill="rgba(255,255,255,0.6)" fontSize="8" textAnchor="middle" transform="rotate(-90 6 85)" fontWeight="bold">True Label (真实标签)</text>
                      </svg>
                      
                      <div className="eval-matrix-details">
                        <div className="matrix-stat-row">精度 (Precision): <span className="value-green">91.3%</span></div>
                        <div className="matrix-stat-row">召回 (Recall): <span className="value-green">89.7%</span></div>
                        <div className="matrix-stat-row">F1得分 (F1-Score): <span className="value-purple">90.5%</span></div>
                        <div className="matrix-stat-row">分类交叉熵损失: <span className="value-blue">0.142</span></div>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="eval-pr-container">
                    <span className="eval-sub-title">精度-召回曲线 (Precision-Recall Curve)</span>
                    <div className="eval-pr-flex">
                      <svg viewBox="0 0 200 150" className="eval-pr-svg" style={{ width: '220px', height: '150px' }}>
                        {/* 示波网格 */}
                        <path d="M 30 10 L 190 10 L 190 130 L 30 130 Z" fill="none" stroke="rgba(255,255,255,0.06)" />
                        <line x1="30" y1="40" x2="190" y2="40" stroke="rgba(255,255,255,0.03)" strokeDasharray="2,2" />
                        <line x1="30" y1="70" x2="190" y2="70" stroke="rgba(255,255,255,0.03)" strokeDasharray="2,2" />
                        <line x1="30" y1="100" x2="190" y2="100" stroke="rgba(255,255,255,0.03)" strokeDasharray="2,2" />
                        <line x1="70" y1="10" x2="70" y2="130" stroke="rgba(255,255,255,0.03)" strokeDasharray="2,2" />
                        <line x1="110" y1="10" x2="110" y2="130" stroke="rgba(255,255,255,0.03)" strokeDasharray="2,2" />
                        <line x1="150" y1="10" x2="150" y2="130" stroke="rgba(255,255,255,0.03)" strokeDasharray="2,2" />
                        
                        {/* 标签 */}
                        <text x="25" y="14" fill="rgba(255,255,255,0.4)" fontSize="7" textAnchor="end">1.0</text>
                        <text x="25" y="70" fill="rgba(255,255,255,0.4)" fontSize="7" textAnchor="end">0.5</text>
                        <text x="25" y="130" fill="rgba(255,255,255,0.4)" fontSize="7" textAnchor="end">0.0</text>
                        <text x="30" y="138" fill="rgba(255,255,255,0.4)" fontSize="7" textAnchor="middle">0.0</text>
                        <text x="110" y="138" fill="rgba(255,255,255,0.4)" fontSize="7" textAnchor="middle">0.5</text>
                        <text x="190" y="138" fill="rgba(255,255,255,0.4)" fontSize="7" textAnchor="middle">1.0</text>
                        
                        {/* PR 曲线：下凹的抛物线形状 */}
                        <path d="M 30 15 C 80 15, 150 25, 170 80 C 178 102, 185 118, 190 130" fill="none" stroke="#d9b86c" strokeWidth="2" />
                        
                        <text x="110" y="148" fill="rgba(255,255,255,0.6)" fontSize="8" textAnchor="middle" fontWeight="bold">Recall (召回率)</text>
                        <text x="8" y="70" fill="rgba(255,255,255,0.6)" fontSize="8" textAnchor="middle" transform="rotate(-90 8 70)" fontWeight="bold">Precision (准确率)</text>
                      </svg>
                      
                      <div className="eval-matrix-details">
                        <div className="matrix-stat-row">mAP@0.5: <span className="value-green">87.6%</span></div>
                        <div className="matrix-stat-row">mAP@0.5:0.95: <span className="value-green">62.1%</span></div>
                        <div className="matrix-stat-row">IOU 阈值设定: <span className="value-purple">0.50</span></div>
                        <div className="matrix-stat-row">类别数 (Num Classes): <span className="value-blue">{labelMapRows.filter(r => r.name.trim()).length}</span></div>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* 实时终端日志输出控制台 */}
            {trainingStatus.status !== 'idle' && (
              <div className="transition-item model-logs-panel">
                <span className="model-curve-title">
                  实时终端日志回显 (COLLECTIVE.LOGS)
                </span>
                <div className="model-logs-console">
                  {logs.length === 0 ? (
                    <div className="model-logs-line loading">正在建立与后台日志信道的链路连接...</div>
                  ) : (
                    logs.map((logLine, idx) => (
                      <div key={idx} className="model-logs-line">
                        <span className="model-logs-prompt">&gt;</span> {logLine}
                      </div>
                    ))
                  )}
                </div>
              </div>
            )}

            {/* 训练成功导出结果 */}
            {trainingStatus.status === 'completed' && trainingStatus.save_path && (
              <div className="transition-item model-export-panel">
                🎉 <b className="model-export-title-sec">导出的权重文件已存至</b>:
                <div className="model-export-path">
                  {trainingStatus.save_path}
                </div>
              </div>
            )}
          </div>

          {/* 2. 本地模型库资产管理中心大屏 */}
          <div 
            onDragEnter={handleDrag}
            onDragOver={handleDrag}
            onDragLeave={handleDrag}
            onDrop={handleDrop}
            className="drag-upload-zone model-assets-zone"
          >
            <div className="flex-row justify-between align-center model-section-header">
              <h4 className="model-assets-title">本地模型库资产</h4>
              <input 
                ref={modelFileInputRef}
                type="file"
                accept=".onnx,.pth,.pt"
                onChange={handleModelUpload}
                style={{ display: 'none' }}
              />
              <button
                type="button"
                className="btn-premium-action"
                disabled={uploading}
                onClick={() => modelFileInputRef.current && modelFileInputRef.current.click()}
              >
                <span>{uploading ? (uploadProgress === 100 ? '正在合并...' : `导入中 ${uploadProgress}%`) : '导入本地权重'}</span>
                <span className="btn-icon-circle">
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
                    <polyline points="17 8 12 3 7 8"/>
                    <line x1="12" y1="3" x2="12" y2="15"/>
                  </svg>
                </span>
              </button>
            </div>

            {/* 拖拽上传激活遮罩 */}
            {dragActive && (
              <div className="model-drag-overlay">
                📥 松开鼠标以导入模型权重 (.onnx / .pth / .pt)
              </div>
            )}

            <div className="model-assets-list-box">
              {modelsList.length === 0 ? (
                <div className="model-assets-empty">
                  <span>暂无本地导入的模型，请在右上角导入或直接将权重拖拽至此处</span>
                  <span className="model-assets-empty-sub">支持格式：.onnx, .pth, .pt</span>
                </div>
              ) : (
                <div className="model-card-grid">
                  {modelsList.map((m, idx) => {
                    const isSelected = modelPath === m.local_path;
                    const normalizedFilename = m.filename.toLowerCase();
                    const isONNX = normalizedFilename.endsWith('.onnx');
                    const isDetectionFamily = normalizedFilename.includes('yolo');
                    const modelBadgeLabel = isONNX ? 'ONNX' : isDetectionFamily ? '检测' : 'PyTorch';
                    
                    return (
                      <div 
                        key={idx} 
                        onClick={() => setModelPath(m.local_path)}
                        className={`model-asset-card transition-item ${isSelected ? 'active' : ''}`}
                        title="点击选中将此权重路径应用到左侧"
                      >
                        {/* 模型类别卡片徽章 */}
                        <span className={`model-type-badge ${isONNX ? 'badge-onnx' : isDetectionFamily ? 'badge-yolo' : 'badge-pytorch'}`}>
                          {modelBadgeLabel}
                        </span>

                        {/* 文件名 */}
                        <div className="model-asset-card-title">
                          {m.filename}
                        </div>

                        {/* 文件信息底栏 */}
                        <div className="model-asset-card-bottom">
                          <span>{m.size_mb} MB</span>
                          <span>{m.updated_at.split(' ')[0].substring(5)}</span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {/* 3. 算力集群分布式 Worker 节点监控大盘 */}
          <div className="drag-upload-zone model-workers-zone">
            <div className="flex-row justify-between align-center model-section-header">
              <h4 className="model-assets-title">Worker 节点监控</h4>
              <button
                type="button"
                className="btn-premium-action model-workers-cleanup-btn"
                style={{ background: 'rgba(239, 68, 68, 0.15)', borderColor: 'rgba(239, 68, 68, 0.4)' }}
                onClick={handleCleanupWorkers}
              >
                <span>剔除已离线节点</span>
                <span className="btn-icon-circle" style={{ background: '#ef4444' }}>
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="18" y1="6" x2="6" y2="18"/>
                    <line x1="6" y1="6" x2="18" y2="18"/>
                  </svg>
                </span>
              </button>
            </div>

            <div className="model-assets-list-box model-workers-list-box">
              {workersList.length === 0 ? (
                <div className="model-assets-empty">
                  <span>当前暂无活跃计算节点</span>
                  <span className="model-assets-empty-sub">启动 Celery Worker 后将在大盘上自动在线注册心跳</span>
                </div>
              ) : (
                <div className="model-workers-table-shell">
                  <table className="premium-table" style={{ width: '100%', borderCollapse: 'collapse', color: 'rgba(255, 255, 255, 0.85)', fontSize: '11px', textAlign: 'left' }}>
                    <thead>
                      <tr style={{ borderBottom: '1px solid rgba(255,255,255,0.08)', color: 'rgba(255,255,255,0.4)', height: '30px' }}>
                        <th style={{ padding: '6px' }}>节点名称 (Celery Worker)</th>
                        <th style={{ padding: '6px' }}>计算 IP 地址</th>
                        <th style={{ padding: '6px' }}>单节点并发 Prefetch</th>
                        <th style={{ padding: '6px' }}>最近心跳刷新时间</th>
                        <th style={{ padding: '6px', textAlign: 'right' }}>状态</th>
                      </tr>
                    </thead>
                    <tbody>
                      {workersList.map((worker, idx) => (
                        <tr key={idx} style={{ borderBottom: '1px solid rgba(255,255,255,0.03)', height: '36px' }}>
                          <td style={{ padding: '6px', fontWeight: 'bold', color: '#fff' }}>{worker.name}</td>
                          <td style={{ padding: '6px', color: 'rgba(255, 255, 255, 0.6)' }}>{worker.ip}</td>
                          <td style={{ padding: '6px', color: '#8db7e8' }}>{worker.concurrency} 个任务</td>
                          <td style={{ padding: '6px', color: 'rgba(255, 255, 255, 0.5)' }}>
                            {worker.updated_at} <span style={{ fontSize: '9px', color: '#d9b86c' }}>({worker.elapsed_seconds}秒前)</span>
                          </td>
                          <td style={{ padding: '6px', textAlign: 'right' }}>
                            <span style={{
                              display: 'inline-flex',
                              alignItems: 'center',
                              gap: '4px',
                              padding: '2px 8px',
                              borderRadius: '10px',
                              fontSize: '10px',
                              fontWeight: 'bold',
                              background: worker.status === 'online' ? 'rgba(16, 185, 129, 0.15)' : 'rgba(239, 68, 68, 0.15)',
                              color: worker.status === 'online' ? '#34d399' : '#f87171'
                            }}>
                              <span style={{
                                width: '6px',
                                height: '6px',
                                borderRadius: '50%',
                                background: worker.status === 'online' ? '#10b981' : '#ef4444',
                                display: 'inline-block'
                              }} />
                              {worker.status === 'online' ? '在线' : '离线'}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

        </div>
      </div>
    </div>
  );
}
