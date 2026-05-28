import React from 'react';

/**
 * 标注资产侧边栏组件
 * 符合 SOLID 单一职责原则，将已标注资产展现与数据集一键打包导出逻辑合并封装
 */
export default function AssetSidebar({
  taskType,
  classLabel,
  bboxes,
  setBboxes,
  showToast,
  handleExport
}) {
  return (
    <div className="double-bezel-outer">
      <div className="double-bezel-inner sidebar-panel">
        <h3 className="labeler-title">已存标注资产</h3>
        
        <div className="labeler-assets-box">
          {taskType === 'classification' ? (
            classLabel ? (
              <div className="transition-item labeler-asset-class-item">
                类别: <span className="labeler-asset-class-value">{classLabel}</span>
              </div>
            ) : (
              <span className="labeler-asset-empty-text">
                本图暂无分类标注
              </span>
            )
          ) : (
            bboxes.length === 0 ? (
              <span className="labeler-asset-empty-text">
                画布上无任何标注框
              </span>
            ) : (
              bboxes.map((b, idx) => (
                <div key={idx} className={`transition-item labeler-asset-bbox-item ${b.is_ai ? 'is-ai' : 'is-manual'}`}>
                  <div className="labeler-asset-bbox-info">
                    <span className={`labeler-asset-bbox-label ${b.is_ai ? 'is-ai' : 'is-manual'}`}>
                      [{idx + 1}] {b.label}
                    </span>
                    <span className="labeler-asset-bbox-coords">
                      {b.polygon ? `分割顶点: ${b.polygon.length}个` : `矩形坐标: [${b.box.map(n => n.toFixed(2)).join(', ')}]`}
                    </span>
                  </div>
                  <button 
                    onClick={() => {
                      setBboxes(bboxes.filter((_, i) => i !== idx));
                      showToast(`已移出标注项：${b.label}`, "info");
                    }}
                    className="labeler-asset-bbox-delete-btn"
                  >
                    删除
                  </button>
                </div>
              ))
            )
          )}
        </div>

        <hr className="labeler-assets-hr" />

        {/* 平台数据集导出大盘 */}
        <h3 className="labeler-export-title">一键打包导出</h3>
        <p className="labeler-export-desc">
          将图库中全部“已标注”样本自动切分为训练集/验证集，并生成标准化标签文件导出。
        </p>

        <div className="flex-column gap-10">
          <button 
            onClick={() => handleExport('coco')} 
            className="btn-premium-action labeler-export-btn" 
          >
            <span>📦 导出 COCO 实例分割</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
          <button 
            onClick={() => handleExport('yolo')} 
            className="btn-premium-action labeler-export-btn" 
          >
            <span>🔥 导出 YOLO 目标检测</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
          <button 
            onClick={() => handleExport('imagenet')} 
            className="btn-premium-action labeler-export-btn" 
          >
            <span>📚 导出 ImageNet 分类集</span>
            <span className="btn-icon-circle">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="9 18 15 12 9 6"/>
              </svg>
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}
