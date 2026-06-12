/**
 * 平面拟合 RANSAC 算法 (融入 CPU 帧率防护罩与自适应降采样)
 */

export const runRansacGroundSegmentation = (pts, iterations = 60, threshold = 0.15) => {
  if (pts.length < 3) return { groundIndices: new Set(), plane: [0, 0, 1, 1.5] };

  // CPU 帧率防护：对于特大点云，在 CPU 端等间距抽样至 4000 点以下再进行 RANSAC 平面拟合，将运算开销控制在毫秒级
  const isLargeData = pts.length > 8000;
  const processPts = isLargeData
    ? pts.filter((_, idx) => idx % Math.ceil(pts.length / 4000) === 0)
    : pts;

  let bestPlane = [0, 0, 1, 1.5];
  let maxInliers = 0;
  let bestInliers = new Set();

  for (let i = 0; i < iterations; i++) {
    const idx1 = Math.floor(Math.random() * processPts.length);
    let idx2 = Math.floor(Math.random() * processPts.length);
    let idx3 = Math.floor(Math.random() * processPts.length);
    while (idx2 === idx1) idx2 = Math.floor(Math.random() * processPts.length);
    while (idx3 === idx1 || idx3 === idx2) idx3 = Math.floor(Math.random() * processPts.length);

    const p1 = processPts[idx1];
    const p2 = processPts[idx2];
    const p3 = processPts[idx3];

    const A = (p2.y - p1.y) * (p3.z - p1.z) - (p2.z - p1.z) * (p3.y - p1.y);
    const B = (p2.z - p1.z) * (p3.x - p1.x) - (p2.x - p1.x) * (p3.z - p1.z);
    const C = (p2.x - p1.x) * (p3.y - p1.y) - (p2.y - p1.y) * (p3.x - p1.x);
    const D = -(A * p1.x + B * p1.y + C * p1.z);

    const len = Math.sqrt(A * A + B * B + C * C);
    if (len === 0) continue;

    const normalA = A / len;
    const normalB = B / len;
    const normalC = C / len;
    const normalD = D / len;

    if (Math.abs(normalC) < 0.8) continue;

    let inliers = new Set();
    // 这里依旧在大点云上评估 inliers 以保障平面法线掩膜的完整性
    for (let j = 0; j < pts.length; j++) {
      const p = pts[j];
      const dist = Math.abs(normalA * p.x + normalB * p.y + normalC * p.z + normalD);
      if (dist < threshold) {
        inliers.add(j);
      }
    }

    if (inliers.size > maxInliers) {
      maxInliers = inliers.size;
      bestInliers = inliers;
      bestPlane = [normalA, normalB, normalC, normalD];
    }
  }
  return { groundIndices: bestInliers, plane: bestPlane };
};
