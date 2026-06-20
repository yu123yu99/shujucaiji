const getDistributionCount = (distribution) => Object.keys(distribution || {}).length;

const formatDistribution = (distribution) => {
  const entries = Object.entries(distribution || {});
  if (entries.length === 0) return '暂无';
  return entries
    .sort(([left], [right]) => String(left).localeCompare(String(right)))
    .map(([name, count]) => `${name} · ${count}`)
    .join('，');
};

export default function TrainingReadinessMetrics({ report, generic }) {
  const metrics = generic
    ? [
        ['可用资产', `${report.usable_samples}/${report.minimum_samples}`],
        ['已标注资产', report.annotated_assets ?? 0],
        ['标注记录', report.annotation_count ?? 0],
        ['数据模态', getDistributionCount(report.modality_distribution)]
      ]
    : [
        ['可用样本', `${report.usable_samples}/${report.minimum_samples}`],
        ['已标注图片', report.annotated_images],
        ['标注记录', report.annotation_count],
        ['有效类别', report.class_count]
      ];

  return (
    <>
      <div className="model-readiness-metrics">
        {metrics.map(([label, value]) => (
          <div key={label}><span>{label}</span><strong>{value}</strong></div>
        ))}
      </div>
      {generic ? (
        <div className="model-readiness-distributions">
          <div>
            <span>模态分布</span>
            <strong>{formatDistribution(report.modality_distribution)}</strong>
          </div>
          <div>
            <span>标注类型</span>
            <strong>{formatDistribution(report.annotation_type_distribution)}</strong>
          </div>
        </div>
      ) : null}
    </>
  );
}
