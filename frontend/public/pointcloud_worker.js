// Point Cloud Parallel Decompress & Filter Worker
// Executed in background thread to keep UI completely lag-free.

self.onmessage = function (e) {
  const { data, voxelSize, xMin, xMax, yMin, yMax, zMin, zMax, minIntensity } = e.data;

  try {
    // 假设输入是 ArrayBuffer (Float32Array [x, y, z, intensity])
    const floatArr = new Float32Array(data);
    const totalFloats = floatArr.length;
    const numPoints = Math.floor(totalFloats / 4);

    const parsedPoints = [];

    // 执行直通滤波，加速渲染且过滤噪点
    for (let i = 0; i < numPoints; i++) {
      const idx = i * 4;
      const x = floatArr[idx];
      const y = floatArr[idx + 1];
      const z = floatArr[idx + 2];
      const intensity = floatArr[idx + 3];

      // 直通滤波范围限制
      if (x < xMin || x > xMax) continue;
      if (y < yMin || y > yMax) continue;
      if (z < zMin || z > zMax) continue;
      if (intensity < minIntensity) continue;

      parsedPoints.push({ x, y, z, intensity });
    }

    // 自适应体素网格压缩 (若 voxelSize 大于 0)
    let finalPoints = parsedPoints;
    if (voxelSize > 0.01) {
      const voxelMap = new Map();
      parsedPoints.forEach(pt => {
        const vx = Math.floor(pt.x / voxelSize);
        const vy = Math.floor(pt.y / voxelSize);
        const vz = Math.floor(pt.z / voxelSize);
        const key = `${vx}_${vy}_${vz}`;

        if (!voxelMap.has(key)) {
          voxelMap.set(key, pt); // 保留体素内的第一个点作为代表
        }
      });
      finalPoints = Array.from(voxelMap.values());
    }

    self.postMessage({ status: 'success', points: finalPoints });
  } catch (err) {
    self.postMessage({ status: 'error', error: err.message });
  }
};
