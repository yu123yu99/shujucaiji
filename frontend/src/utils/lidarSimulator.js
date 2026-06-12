/**
 * 模拟生成原始雷达点云二进制字节流 (用于仿真服务器 ArrayBuffer 二进制流数据)
 */

export const generateRawPointCloudArrayBuffer = (id) => {
  const pointsList = [];
  const idFactor = (id % 5) * 0.1;

  // 地面点 (Z = -1.5)
  for (let x = -4; x <= 4; x += 0.4) {
    for (let y = -4; y <= 4; y += 0.4) {
      pointsList.push(x, y, -1.5, 0.3 + Math.random() * 0.2);
    }
  }
  // 障碍物点（中心位置因 id 发生微移，展示多帧差异）
  const cx = 0.2 + idFactor;
  const cy = 2.0;
  const cz = -0.5;
  const carW = 1.0, carH = 2.0, carD = 1.2;
  const cosY = Math.cos(0.3);
  const sinY = Math.sin(0.3);

  for (let i = 0; i < 600; i++) {
    const u = Math.random() - 0.5;
    const v = Math.random() - 0.5;
    const w = Math.random() - 0.5;

    const localX = u * carW;
    const localY = v * carH;
    const localZ = w * carD;

    const worldX = cx + (localX * cosY - localY * sinY);
    const worldY = cy + (localX * sinY + localY * cosY);
    const worldZ = cz + localZ;

    pointsList.push(worldX, worldY, worldZ, 0.7 + Math.random() * 0.3);
  }

  // LiDAR rings
  for (let r = 1.0; r < 5.0; r += 0.8) {
    const ringPointsCount = Math.floor(r * 40);
    for (let angle = 0; angle < Math.PI * 2; angle += (Math.PI * 2) / ringPointsCount) {
      pointsList.push(Math.cos(angle) * r, Math.sin(angle) * r, -1.5 + Math.sin(r * 2) * 0.05, 0.4);
    }
  }

  const floatArr = new Float32Array(pointsList);
  return floatArr.buffer;
};
