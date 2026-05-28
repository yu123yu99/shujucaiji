import React from 'react';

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
        <span className="processor-video-import-hint">直接导入本地文件：</span>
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
          {uploading ? '上传中...' : '上传视频'}
        </button>
      </div>

      {videoTasks.length > 0 && (
        <div className="processor-video-tasks-container transition-item" style={{ marginTop: '20px', borderTop: '1px solid var(--border-color)', paddingTop: '15px' }}>
          <label className="processor-pipeline-label" style={{ marginBottom: '10px', display: 'block' }}>🎬 后台视频处理队列 ({videoTasks.length})</label>
          <div className="flex-column gap-10 overflow-auto" style={{ maxHeight: '200px' }}>
            {videoTasks.map((task) => {
              const isDone = task.status === 'completed';
              const isFailed = task.status === 'failed';
              const percent = task.progress || 0;
              return (
                <div key={task.task_id} className="pipeline-item" style={{ borderLeft: isDone ? '2px solid var(--success)' : isFailed ? '2px solid var(--danger)' : '2px solid var(--info)' }}>
                  <div className="processor-pipeline-item-desc" style={{ flex: 1 }}>
                    <span className="processor-pipeline-item-title" style={{ fontSize: '11px', display: 'block', textOverflow: 'ellipsis', overflow: 'hidden', whiteSpace: 'nowrap', maxWidth: '180px' }}>
                      {task.video_path.substring(task.video_path.lastIndexOf('\\') + 1).substring(task.video_path.lastIndexOf('/') + 1)}
                    </span>
                    <span className="processor-pipeline-item-params" style={{ fontSize: '9px', display: 'block', color: 'var(--text-secondary)' }}>
                      {task.message}
                    </span>
                    {!isDone && !isFailed && (
                      <div className="tech-progress-bar" style={{ height: '3px', marginTop: '5px' }}>
                        <div className="tech-progress-fill" style={{ width: `${percent}%` }} />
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
            })}
          </div>
        </div>
      )}
    </div>
  );
}
