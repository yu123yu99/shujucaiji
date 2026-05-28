import React, { useState, useEffect, useRef } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import { apiService } from '../services/api';
import '../App.css';

export default function ModelTab({ showToast, showAlert, showConfirm }) {
  const containerRef = useRef(null);
  // 微调配置与任务类型
  const [taskType, setTaskType] = useState('classification'); // classification, detection, segmentation
  const [modelPath, setModelPath] = useState('data/models/resnet50.pth');
  const [backbone, setBackbone] = useState('resnet50');
  const [labelMapInput, setLabelMapInput] = useState('{"cat": 0, "dog": 1}');
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState(null);

  // 本地权重列表与上传状态
  const [modelsList, setModelsList] = useState([]);
  const [uploading, setUploading] = useState(false);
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

  // 1. 本地权重列表或任务类型切换时，对权重卡片做 stagger 交错翻转入场
  useGSAP(() => {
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
    if (taskType === 'classification') {
      setModelPath('data/models/resnet50.pth');
      setBackbone('resnet50');
    } else if (taskType === 'detection') {
      setModelPath('data/models/yolov8n.pt');
      setBackbone('yolov8');
    } else if (taskType === 'segmentation') {
      setModelPath('data/models/yolov8n-seg.pt');
      setBackbone('yolov8-seg');
    }
  }, [taskType]);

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
  }, []);

  useEffect(() => {
    let intervalId = null;

    if (trainingStatus.status === 'training') {
      intervalId = setInterval(async () => {
        const status = await fetchStatus();
        if (status === 'completed' || status === 'failed' || status === 'idle') {
          clearInterval(intervalId);
          loadModelsList(); // 训练完成刷新模型列表
          if (status === 'completed') {
            showToast("本地权重微调完成！新权重已生成并入库归档", "success");
          } else if (status === 'failed') {
            showToast("本地模型微调异常中断，请检查 GPU 内存与配置项", "error");
          }
        }
      }, 1200);
    }

    return () => {
      if (intervalId) clearInterval(intervalId);
    };
  }, [trainingStatus.status]);

  const handleStartFineTune = async (e) => {
    e.preventDefault();
    setLoading(true);
    setMessage(null);
    setHistory([]); // 清空历史
    
    try {
      let parsedLabelMap;
      try {
        parsedLabelMap = JSON.parse(labelMapInput);
      } catch (err) {
        throw new Error('类别映射格式错误，必须为合法的 JSON 对象。例如: {"cat": 0, "dog": 1}');
      }
      
      await apiService.startFineTune(modelPath, backbone, parsedLabelMap, taskType, augment, augmentFactor);
      showToast("微调进程已在后台孵化启动，正在拉取已标注数据集...", "success");
      
      setTimeout(fetchStatus, 500);
    } catch (err) {
      showToast(`微调启动失败: ${err.message}`, "error");
    } finally {
      setLoading(false);
    }
  };

  const handleFetchAutoLabels = async () => {
    try {
      const res = await apiService.getDatasetClasses(taskType);
      if (res.status === 'success' && res.classes && res.classes.length > 0) {
        const generatedMap = {};
        res.classes.forEach((c, idx) => {
          generatedMap[c] = idx;
        });
        setLabelMapInput(JSON.stringify(generatedMap));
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
    showToast("正在上传导入本地权重文件，请稍候...", "info");

    try {
      const res = await apiService.uploadModel(file);
      showToast(`模型权重文件 ${res.filename} 成功导入平台模型资产大盘！`, "success");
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
      showToast("正在通过拖拽接收导入权重...", "info");
      try {
        const res = await apiService.uploadModel(file);
        showToast(`权重文件 ${res.filename} 成功拖拽导入！`, "success");
        await loadModelsList();
      } catch (err) {
        showToast(`模型权重上传失败: ${err.message}`, "error");
      } finally {
        setUploading(false);
      }
    }
  };

  const progressPercent = trainingStatus.total_epochs > 0 ? (trainingStatus.current_epoch / trainingStatus.total_epochs) * 100 : 0;

  return (
    <div ref={containerRef} className="model-container">
      {/* 左侧微调配置 */}
      <div className="double-bezel-outer">
        <div className="double-bezel-inner sidebar-panel">
          
          {/* 微调任务模式切换 */}
          <div className="tab-select-container">
            <button
              type="button"
              onClick={() => setTaskType('classification')}
              className={`tab-select-btn ${taskType === 'classification' ? 'active' : ''}`}
            >
              分类微调
            </button>
            <button
              type="button"
              onClick={() => setTaskType('detection')}
              className={`tab-select-btn ${taskType === 'detection' ? 'active' : ''}`}
            >
              检测微调
            </button>
            <button
              type="button"
              onClick={() => setTaskType('segmentation')}
              className={`tab-select-btn ${taskType === 'segmentation' ? 'active' : ''}`}
            >
              分割微调
            </button>
          </div>

          <h3 className="model-title-row">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="model-icon">
              <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>
            </svg>
            <span className="model-title">已标注数据反哺微调</span>
          </h3>
          
          <p className="model-desc">
            {taskType === 'classification' 
              ? '自动提取数据库中所有已标注“图像分类”数据，在后台调用 PyTorch 重训分类权重。' 
              : taskType === 'detection'
              ? '自动拉取数据库中已标注的检测框，自动组装为标准 YOLO 训练集以微调 YOLO 检测模型。'
              : '自动提取多边形实例分割标注，格式化为 YOLOv8-seg 结构以微调多边形分割模型。'}
          </p>

          <form onSubmit={handleStartFineTune} className="flex-column gap-16">
            <div className="model-grid-1-1">
              <div className="flex-column gap-10">
                <label className="model-label">模型骨架网络</label>
                {taskType === 'classification' ? (
                  <select value={backbone} onChange={(e) => setBackbone(e.target.value)} className="input-field model-select">
                    <option value="resnet50">ResNet-50</option>
                    <option value="resnet18">ResNet-18</option>
                    <option value="mobilenet_v3">MobileNet V3</option>
                  </select>
                ) : taskType === 'detection' ? (
                  <select value={backbone} onChange={(e) => setBackbone(e.target.value)} className="input-field model-select">
                    <option value="yolov8">YOLOv8 Nano (yolov8n)</option>
                    <option value="yolov8s">YOLOv8 Small (yolov8s)</option>
                  </select>
                ) : (
                  <select value={backbone} onChange={(e) => setBackbone(e.target.value)} className="input-field model-select">
                    <option value="yolov8-seg">YOLOv8n-seg (分割骨架)</option>
                    <option value="yolov8s-seg">YOLOv8s-seg (分割骨架)</option>
                  </select>
                )}
              </div>
              
              <div className="flex-column gap-10">
                <label className="model-label">底座权重路径 (可在右侧选中)</label>
                <input 
                  type="text" 
                  className="input-field" 
                  value={modelPath} 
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
                  💡 一键拉取已有标签
                </button>
              </div>
              <textarea 
                className="input-field model-textarea" 
                value={labelMapInput}
                onChange={(e) => setLabelMapInput(e.target.value)}
                required
              />
              <span className="model-textarea-hint">
                必须严格符合 JSON 字典规范，键为字符串类名，值为递增整型类别ID。可以点击右上方按钮自动生成。
              </span>
            </div>
            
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
              disabled={loading || trainingStatus.status === 'training'}
            >
              <span>{trainingStatus.status === 'training' ? '🔒 训练信道被占用中' : '🚀 启动标注反哺微调'}</span>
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
        <div className="double-bezel-inner main-display-panel">
          
          {/* 1. 仪表盘监控卡片 */}
          <div className="model-monitor-panel">
            <div className="model-monitor-header">
              <span className="model-monitor-title">📊 微调实时状态监测</span>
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
                  <span>{progressPercent.toFixed(0)}%</span>
                </div>
                <div className="tech-progress-bar">
                  <div 
                    className="tech-progress-fill"
                    style={{ width: `${progressPercent}%` }}
                  />
                </div>
              </div>
            )}

            {/* 实时的评价指标面板 */}
            {trainingStatus.status !== 'idle' && (
              <div className="stat-card-grid">
                <div className="stat-card-blue">
                  <span className="stat-title-blue">TRAIN ACC (训练准确率)</span>
                  <div className="stat-value">{trainingStatus.accuracy}%</div>
                  <span className="model-textarea-hint">Loss: {trainingStatus.loss}</span>
                </div>
                
                <div className="stat-card-purple">
                  <span className="stat-title-purple">VAL ACC (验证准确率)</span>
                  <div className="stat-value">{trainingStatus.val_accuracy}%</div>
                  <span className="model-textarea-hint">Loss: {trainingStatus.val_loss}</span>
                </div>
              </div>
            )}

            {/* SVG 趋势折线图 */}
            {history.length > 0 && (
              <div className="transition-item model-curve-panel">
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
                    
                    const getX = (epoch) => 40 + ((epoch - 1) / (maxEpoch - 1)) * 340;
                    const getLossY = (loss) => 140 - (loss / maxLoss) * 110;
                    const getAccY = (acc) => 140 - (acc / 100) * 110;
 
                    let lossPath = "";
                    let accPath = "";
                    let valAccPath = "";
 
                    history.forEach((pt, idx) => {
                      const x = getX(pt.epoch);
                      const yLoss = getLossY(pt.loss);
                      const yAcc = getAccY(pt.accuracy);
                      const yValAcc = getAccY(pt.val_accuracy);
 
                      if (idx === 0) {
                        lossPath = `M ${x} ${yLoss}`;
                        accPath = `M ${x} ${yAcc}`;
                        valAccPath = `M ${x} ${yValAcc}`;
                      } else {
                        lossPath += ` L ${x} ${yLoss}`;
                        accPath += ` L ${x} ${yAcc}`;
                        valAccPath += ` L ${x} ${yValAcc}`;
                      }
                    });
 
                    const lastPt = history[history.length - 1];
                    const lastX = getX(lastPt.epoch);
                    const lastAccY = getAccY(lastPt.accuracy);
                    const lastLossY = getLossY(pt => pt.loss);
 
                    return (
                      <>
                        {history.map((pt) => (
                          <text key={pt.epoch} x={getX(pt.epoch)} y="152" fill="rgba(255,255,255,0.4)" fontSize="8" textAnchor="middle">
                            Ep.{pt.epoch}
                          </text>
                        ))}
 
                        {/* Loss (青色 #06b6d4) */}
                        <path d={lossPath} fill="none" stroke="#06b6d4" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" style={{ filter: 'drop-shadow(0px 0px 4px rgba(6,182,212,0.6))' }} />
                        
                        {/* Train Acc (翡翠绿 var(--accent-color)) */}
                        <path d={accPath} fill="none" stroke="var(--accent-color)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" style={{ filter: 'drop-shadow(0px 0px 4px rgba(16,185,129,0.6))' }} />
                        
                        {/* Val Acc (亮绿 #34d399) */}
                        <path d={valAccPath} fill="none" stroke="#34d399" strokeWidth="1.5" strokeDasharray="3,2" strokeLinecap="round" strokeLinejoin="round" />
 
                        {history.map((pt) => (
                          <g key={pt.epoch}>
                            <circle cx={getX(pt.epoch)} cy={getLossY(pt.loss)} r="3.5" fill="#06b6d4" stroke="#020305" strokeWidth="1" />
                            <circle cx={getX(pt.epoch)} cy={getAccY(pt.accuracy)} r="3.5" fill="var(--accent-color)" stroke="#020305" strokeWidth="1" />
                          </g>
                        ))}

                        {/* 最新训练点的脉冲雷达圆 */}
                        <circle cx={lastX} cy={lastAccY} r="9" fill="none" stroke="var(--accent-color)" strokeWidth="1.5" className="pulse-circle" style={{ transformOrigin: `${lastX}px ${lastAccY}px` }} />
                      </>
                    );
                  })()}
                </svg>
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
            className="drag-upload-zone"
          >
            <div className="flex-row justify-between align-center">
              <h4 className="model-assets-title">📦 本地模型库资产大盘</h4>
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
                <span>{uploading ? '导入中...' : '导入本地权重'}</span>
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
                    const isONNX = m.filename.endsWith('.onnx');
                    const isYOLO = m.filename.endsWith('.pt') || m.filename.includes('yolo');
                    
                    return (
                      <div 
                        key={idx} 
                        onClick={() => setModelPath(m.local_path)}
                        className={`model-asset-card transition-item ${isSelected ? 'active' : ''}`}
                        title="点击选中将此权重路径应用到左侧"
                      >
                        {/* 模型类别卡片徽章 */}
                        <span className={`model-type-badge ${isONNX ? 'badge-onnx' : isYOLO ? 'badge-yolo' : 'badge-pytorch'}`}>
                          {isONNX ? 'ONNX' : isYOLO ? 'YOLO' : 'PyTorch'}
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

        </div>
      </div>
    </div>
  );
}
