import { useState, useEffect, useRef } from 'react';
import { gsap } from 'gsap';

/**
 * 视频异步处理单行任务进度组件，集成 GSAP 数值缓动以实现高品质 UI
 */
function VideoTaskRow({ task, showConfirm, apiService, showToast, loadVideoTasks }) {
  const isDone = task.status === 'completed';
  const isFailed = task.status === 'failed';
  const targetPercent = task.progress || 0;

  const [smoothPercent, setSmoothPercent] = useState(0);
  const percentRef = useRef({ val: 0 });

  useEffect(() => {
    if (isDone || isFailed) {
      return undefined;
    }
    const tween = gsap.to(percentRef.current, {
      val: targetPercent,
      duration: 0.8,
      ease: "power2.out",
      onUpdate: () => {
        setSmoothPercent(percentRef.current.val);
      }
    });
    return () => tween.kill();
  }, [targetPercent, isDone, isFailed]);

  const displayedPercent = isDone ? 100 : smoothPercent;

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
            <div className="tech-progress-fill" style={{ width: `${displayedPercent}%` }} />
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
  const [sampleRate, setSampleRate] = useState(1.0);
  const [extractMethod, setExtractMethod] = useState('fps');
  const [motionThreshold, setMotionThreshold] = useState(5.0);
  const [importing, setImporting] = useState(false);
  const [importProgress, setImportProgress] = useState(0);
  const [importStatusMessage, setImportStatusMessage] = useState('');
  const [autoCaption, setAutoCaption] = useState(false);
  const [autoVqa, setAutoVqa] = useState(false);
  const [vqaQuestion, setVqaQuestion] = useState('');

  const handleImportFrames = async () => {
    if (!selectedVideo) return;
    setImporting(true);
    setImportProgress(0);
    setImportStatusMessage("正在提交抽帧预标注任务...");

    try {
      const res = await apiService.importVideoFrames(
        selectedVideo.local_path,
        parseFloat(sampleRate),
        extractMethod,
        parseFloat(motionThreshold),
        autoCaption,
        autoVqa,
        autoVqa ? (vqaQuestion.trim() || null) : null
      );

      const taskId = res.task_id;
      if (!taskId) {
        throw new Error("后端未返回合法的任务ID");
      }

      showToast("✓ 任务已成功提交到后台排队队列！开始进行流式进度接收。", "info");

      const sseUrl = `/api/import-frames/sse?task_id=${taskId}`;
      const eventSource = new EventSource(sseUrl);

      eventSource.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.status === 'processing' || data.status === 'pending') {
            setImportProgress(data.progress || 0);
            setImportStatusMessage(data.message || '正在处理中...');
          } else if (data.status === 'completed') {
            setImportProgress(100);
            setImportStatusMessage(data.message || '切帧完成！');
            showToast(data.message || '✓ 视频抽帧与 AI 自动预标注全部完成！', 'success');
            setImporting(false);
            eventSource.close();
          } else if (data.status === 'failed') {
            setImportStatusMessage(`❌ 失败: ${data.message}`);
            showToast(`切帧失败: ${data.message}`, 'error');
            setImporting(false);
            eventSource.close();
          }
        } catch (e) {
          console.error("解析 SSE 数据失败:", e);
        }
      };

      eventSource.onerror = (err) => {
        console.error("SSE 异常断开，自动降级为轮询模式:", err);
        let pollCount = 0;
        const interval = setInterval(async () => {
          pollCount++;
          try {
            const statusData = await apiService.getVideoImportStatus(taskId);
            if (statusData.status === 'processing' || statusData.status === 'pending') {
              setImportProgress(statusData.progress || 0);
              setImportStatusMessage(statusData.message || '正在处理中...');
            } else if (statusData.status === 'completed') {
              setImportProgress(100);
              setImportStatusMessage(statusData.message || '切帧完成！');
              showToast(statusData.message || '✓ 视频抽帧与 AI 自动预标注全部完成！', 'success');
              setImporting(false);
              clearInterval(interval);
            } else if (statusData.status === 'failed') {
              setImportStatusMessage(`❌ 失败: ${statusData.message}`);
              showToast(`切帧失败: ${statusData.message}`, 'error');
              setImporting(false);
              clearInterval(interval);
            }
          } catch (pollErr) {
            console.error("轮询失败:", pollErr);
          }
          if (pollCount > 100) {
            setImporting(false);
            clearInterval(interval);
          }
        }, 800);
        eventSource.close();
      };

    } catch (err) {
      showToast(`抽帧任务提交失败: ${err.message}`, "error");
      setImporting(false);
    }
  };

  if (activeMode !== 'video') return null;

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
          <label className="processor-label-text" style={{ color: 'var(--accent-color)', fontWeight: 'bold' }}>资产流转：视频抽帧导入数据集</label>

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

          <div className="flex-column gap-10" style={{ borderTop: '1px solid rgba(255,255,255,0.05)', paddingTop: '10px', marginTop: '5px', marginBottom: '5px' }}>
            <label style={{ fontSize: '10px', color: 'var(--accent-color)', fontWeight: 'bold' }}>AI 自动预标注配置</label>

            <div className="flex-row align-center gap-10">
              <input
                type="checkbox"
                id="autoCaption"
                checked={autoCaption}
                onChange={(e) => setAutoCaption(e.target.checked)}
                style={{ cursor: 'pointer' }}
              />
              <label htmlFor="autoCaption" style={{ fontSize: '11px', color: '#fff', cursor: 'pointer' }}>自动生成多模态 Caption</label>
            </div>

            <div className="flex-row align-center gap-10">
              <input
                type="checkbox"
                id="autoVqa"
                checked={autoVqa}
                onChange={(e) => setAutoVqa(e.target.checked)}
                style={{ cursor: 'pointer' }}
              />
              <label htmlFor="autoVqa" style={{ fontSize: '11px', color: '#fff', cursor: 'pointer' }}>自动生成视觉问答对 (VQA)</label>
            </div>

            {autoVqa && (
              <div className="flex-column gap-5" style={{ marginTop: '5px' }}>
                <label style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>自定义 VQA 提问词 (留空则默认通用问题)</label>
                <input
                  type="text"
                  placeholder="例如: 画面里有什么车？"
                  value={vqaQuestion}
                  onChange={(e) => setVqaQuestion(e.target.value)}
                  className="input-field"
                  style={{ fontSize: '11px', height: '24px', padding: '0 4px', background: '#0e121a', border: '1px solid rgba(255,255,255,0.08)', color: '#fff' }}
                />
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={handleImportFrames}
            disabled={importing}
            className="btn-premium-action"
            style={{ width: '100%', height: '28px', justifyContent: 'center', fontSize: '11px', display: 'flex', alignItems: 'center' }}
          >
            <span>{importing ? '抽帧数据落库中...' : '一键抽帧导入图片大盘'}</span>
          </button>

          {importing && (
            <div style={{ marginTop: '8px', padding: '6px', background: 'rgba(255,255,255,0.01)', border: '1px solid rgba(255,255,255,0.03)', borderRadius: '4px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.6)', marginBottom: '3px', fontFamily: 'monospace' }}>
                <span style={{ textOverflow: 'ellipsis', overflow: 'hidden', whiteSpace: 'nowrap', maxWidth: '180px' }}>{importStatusMessage || '正在切帧预标注...'}</span>
                <span style={{ color: 'var(--accent-color)', fontWeight: 'bold' }}>{importProgress}%</span>
              </div>
              <div className="shimmer-placeholder" style={{ height: '4px', background: 'rgba(255,255,255,0.03)', borderRadius: '2px', overflow: 'hidden' }}>
                <div style={{ width: `${importProgress}%`, height: '100%', background: 'var(--accent-color)', boxShadow: 'none', transition: 'width 0.3s ease-out' }} />
              </div>
            </div>
          )}
        </div>
      )}

      <div className="flex-column gap-10 processor-video-inner-panel">
        <label className="processor-label-text">实时融合检测模型</label>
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
          <label className="processor-pipeline-label" style={{ marginBottom: '10px', display: 'block' }}>后台视频处理队列 ({videoTasks.length})</label>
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
