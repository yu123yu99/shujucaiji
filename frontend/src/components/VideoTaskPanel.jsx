import React, { useState, useEffect } from 'react';
import { gsap } from 'gsap';

/**
 * 视频异步处理单行任务进度组件，集成 GSAP 数值缓动以实现高品质 UI
 */
function VideoTaskRow({ task, showConfirm, apiService, showToast, loadVideoTasks }) {
  const isDone = task.status === 'completed';
  const isFailed = task.status === 'failed';
  const targetPercent = task.progress || 0;
  
  const [smoothPercent, setSmoothPercent] = useState(0);

  useEffect(() => {
    if (!isDone && !isFailed) {
      gsap.to({ val: smoothPercent }, {
        val: targetPercent,
        duration: 0.8,
        ease: "power2.out",
        onUpdate: function() {
          setSmoothPercent(this.targets()[0].val);
        }
      });
    } else if (isDone) {
      setSmoothPercent(100);
    }
  }, [targetPercent, isDone, isFailed]);

  return (
    <div className="pipeline-item" style={{ borderLeft: isDone ? '2px solid var(--success)' : isFailed ? '2px solid var(--danger)' : '2px solid var(--info)' }}>
      <div className="processor-pipeline-item-desc" style={{ flex: 1 }}>
        <span className="processor-pipeline-item-title" style={{ fontSize: '11px', display: 'block', textOverflow: 'ellipsis', overflow: 'hidden', whiteSpace: 'nowrap', maxWidth: '180px' }}>
          {task.video_path.substring(task.video_path.lastIndexOf('\\') + 1).substring(task.video_path.lastIndexOf('/') + 1)}
        </span>
        <span className="processor-pipeline-item-params" style={{ fontSize: '9px', display: 'block', color: 'var(--text-secondary)' }}>
          {task.message}
        </span>
        {!isDone && !isFailed && (
          <div className="tech-progress-bar" style={{ height: '3px', marginTop: '5px' }}>
            <div className="tech-progress-fill" style={{ width: `${smoothPercent}%` }} />
          </div>
        )}
      </div>
      <button
        onClick={async (e) => {
          e.stopPropagation();
          showConfirm("物理清理转码视频", "您确定要彻底物理删除这个视频处理任务记录以及它导出的转码 MP4 文件吗？此操作可直接释放大量磁盘空间！", async () => {
            try {
              await apiService.deleteVideoTask(task.task_id);
              showToast("视频记录及物理导出文件已彻底清除！", "success");
              loadVideoTasks();
            } catch (err) {
              showToast(`清理失败: ${err.message}`, "error");
            }
          });
        }}
        className="processor-pipeline-remove-btn"
        style={{ fontSize: '11px', color: 'var(--danger)' }}
      >
        🗑️
      </button>
    </div>
  );
}

/**
 * 视频算子配置与后台转码任务队列组件
 * 符合 SOLID 单一职责原则，将视频管理控制与异步轮询任务状态展现独立封装
 */
export default function VideoTaskPanel({
  activeMode,
  selectedVideo,
  setSelectedVideo,
  videosList,
  selectedYoloModel,
  setSelectedYoloModel,
  yoloModelsList,
  loadYoloModels,
  uploading,
  uploadProgress,
  triggerFileInput,
  fileInputRef,
  handleVideoUpload,
  videoTasks,
  showConfirm,
  apiService,
  showToast,
  loadVideoTasks
}) {
  if (activeMode !== 'video') return null;

  const [sampleRate, setSampleRate] = useState(1.0);
  const [extractMethod, setExtractMethod] = useState('fps');
  const [motionThreshold, setMotionThreshold] = useState(5.0);
  const [importing, setImporting] = useState(false);

  const handleImportFrames = async () => {
    if (!selectedVideo) return;
    setImporting(true);
    showToast("流式抽帧导入数据大盘中，请稍候...", "info");
    try {
      const res = await apiService.importVideoFrames(
        selectedVideo.local_path,
        parseFloat(sampleRate),
        extractMethod,
        parseFloat(motionThreshold)
      );
      showToast(`成功从视频中抽出 ${res.imported_count} 帧并注册导入数据集大盘！`, "success");
    } catch (err) {
      showToast(`抽帧导入失败: ${err.message}`, "error");
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="transition-item flex-column gap-10 processor-video-panel">
      <div className="flex-column gap-10">
        <label className="processor-label-text">选择已采集视频</label>
        <select
          className="input-field processor-select-field"
          value={selectedVideo ? selectedVideo.local_path : ''}
          onChange={(e) => {
            const target = videosList.find(v => v.local_path === e.target.value);
            if (target) setSelectedVideo(target);
          }}
        >
          {videosList.length === 0 && <option value="">暂无视频，请上传</option>}
          {videosList.map((v, idx) => (
            <option key={idx} value={v.local_path}>{v.filename}</option>
          ))}
        </select>
      </div>

      {selectedVideo && (
        <div className="flex-column gap-10 processor-video-inner-panel" style={{ border: '1px solid rgba(16, 185, 129, 0.15)', padding: '10px', borderRadius: '4px', background: 'rgba(255,255,255,0.01)' }}>
          <label className="processor-label-text" style={{ color: 'var(--accent-color)', fontWeight: 'bold' }}>⚡ 资产流转：视频抽帧导入数据集</label>
          
          <div className="flex-row justify-between align-center gap-10">
            <div className="flex-column gap-5" style={{ flex: 1 }}>
              <label style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>抽帧模式</label>
              <select 
                value={extractMethod} 
                onChange={(e) => setExtractMethod(e.target.value)}
                className="input-field" 
                style={{ fontSize: '11px', height: '24px', padding: '0 4px', background: '#0e121a', border: '1px solid rgba(255,255,255,0.08)', color: '#fff' }}
              >
                <option value="fps">定频抽样 (FPS)</option>
                <option value="motion">高动能突变检测 (Motion)</option>
              </select>
            </div>
            
            <div className="flex-column gap-5" style={{ flex: 1 }}>
              <label style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>采样率 (每秒几帧)</label>
              <input 
                type="number" 
                min="0.1" 
                max="10.0" 
                step="0.1" 
                value={sampleRate} 
                onChange={(e) => setSampleRate(e.target.value)} 
                className="input-field" 
                style={{ fontSize: '11px', height: '24px', padding: '0 4px', background: '#0e121a', border: '1px solid rgba(255,255,255,0.08)', color: '#fff' }}
              />
            </div>
          </div>

          {extractMethod === 'motion' && (
            <div className="flex-column gap-5">
              <label style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>动能突变阀值: {motionThreshold}%</label>
              <input 
                type="range" 
                min="0.5" 
                max="20.0" 
                step="0.5" 
                value={motionThreshold} 
                onChange={(e) => setMotionThreshold(parseFloat(e.target.value))} 
                className="cyber-range-slider" 
              />
            </div>
          )}

          <button
            type="button"
            onClick={handleImportFrames}
            disabled={importing}
            className="btn-premium-action"
            style={{ width: '100%', height: '28px', justifyContent: 'center', fontSize: '11px', display: 'flex', alignItems: 'center' }}
          >
            <span>{importing ? '⏳ 抽帧数据落库中...' : '🎬 一键抽帧导入图片大盘'}</span>
          </button>
        </div>
      )}

      <div className="flex-column gap-10 processor-video-inner-panel">
        <label className="processor-label-text">实时融合 YOLO 检测模型</label>
        <select
          className="input-field processor-select-field"
          value={selectedYoloModel}
          onChange={(e) => setSelectedYoloModel(e.target.value)}
          onFocus={loadYoloModels}
        >
          <option value="">-- 不融合 AI 检测（纯预处理） --</option>
          {yoloModelsList.map((m, idx) => (
            <option key={idx} value={m.local_path}>{m.filename}</option>
          ))}
        </select>
      </div>
      
      <div className="processor-video-action-row">
        <span className="processor-video-import-hint">直接导入本地 file：</span>
        <input
          ref={fileInputRef}
          type="file"
          accept="video/*"
          onChange={handleVideoUpload}
          style={{ display: 'none' }}
        />
        <button
          type="button"
          className="btn-secondary processor-video-upload-btn"
          disabled={uploading}
          onClick={triggerFileInput}
        >
          {uploading ? (uploadProgress === 100 ? '正在合并...' : `上传中 ${uploadProgress}%`) : '上传视频'}
        </button>
      </div>

      {videoTasks.length > 0 && (
        <div className="processor-video-tasks-container transition-item" style={{ marginTop: '20px', borderTop: '1px solid var(--border-color)', paddingTop: '15px' }}>
          <label className="processor-pipeline-label" style={{ marginBottom: '10px', display: 'block' }}>🎬 后台视频处理队列 ({videoTasks.length})</label>
          <div className="flex-column gap-10 overflow-auto" style={{ maxHeight: '200px' }}>
            {videoTasks.map((task) => (
              <VideoTaskRow
                key={task.task_id}
                task={task}
                showConfirm={showConfirm}
                apiService={apiService}
                showToast={showToast}
                loadVideoTasks={loadVideoTasks}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
